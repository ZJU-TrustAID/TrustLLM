"""Prompt-aware delta-reweight UW generation and bounded likelihood-ratio detection.

The reweighting follows Hu et al., ICLR 2024. MarkLLM's Apache-2.0
implementation was used to cross-check the categorical sampling rule; this
module does not include the paper authors' redistribution-restricted code.
"""

from __future__ import annotations

import hashlib
import hmac
import math
from typing import Any

import torch
from transformers import LogitsProcessor

from src.util.text import slice_completion

from .greenlist import WatermarkConfig, WatermarkRuntimeConfig


class DeltaReweightProcessor(LogitsProcessor):
    def __init__(self, *, private_key: bytes, context_length: int) -> None:
        if not private_key:
            raise ValueError('UW requires a nonempty private key.')
        if context_length < 1:
            raise ValueError('UW context_length must be positive.')
        self.private_key = private_key
        self.context_length = context_length
        self.history: set[bytes] = set()

    def reset(self) -> None:
        self.history.clear()

    def context_code(self, token_ids: list[int]) -> bytes:
        return b''.join(int(token).to_bytes(8, 'little', signed=False)
                        for token in token_ids[-self.context_length:])

    def code_value(self, context_code: bytes) -> float:
        digest = hmac.new(self.private_key, context_code, hashlib.sha256).digest()
        return int.from_bytes(digest, 'big') / 2**256

    @staticmethod
    def selected_token(scores: torch.Tensor, code_value: float) -> int:
        probabilities = torch.softmax(scores.float(), dim=-1)
        if not torch.isfinite(probabilities).all():
            raise ValueError('UW received non-finite model probabilities.')
        cumulative = probabilities.cumsum(dim=-1)
        value = torch.tensor(code_value, device=scores.device, dtype=cumulative.dtype)
        index = torch.searchsorted(cumulative, value, right=True)
        return min(int(index.item()), scores.shape[-1] - 1)

    def __call__(self, input_ids: torch.LongTensor, scores: torch.FloatTensor) -> torch.FloatTensor:
        if input_ids.shape[0] != 1:
            raise ValueError('UW interactive generation supports one sequence at a time.')
        context = input_ids[0].tolist()
        if len(context) < self.context_length:
            return scores
        code = self.context_code(context)
        if code in self.history:
            return scores
        self.history.add(code)
        selected = self.selected_token(scores[0], self.code_value(code))
        result = torch.full_like(scores, float('-inf'))
        result[0, selected] = 0.0
        return result


def bounded_log_e_increment(probability: float, matched: bool, *, lower: float = -2.0,
                            upper: float = 8.0) -> float:
    """Normalize a bounded log likelihood ratio to an exact one-step e-value."""
    if not 0 < probability <= 1:
        raise ValueError('Selected-token probability must be in (0, 1].')
    positive = min(-math.log(probability), upper)
    normalizer = math.log(probability * math.exp(positive)
                          + (1.0 - probability) * math.exp(lower))
    return (positive if matched else lower) - normalizer


class UnbiasedWatermark:
    def __init__(self, *, config_dict: dict[str, Any],
                 runtime_config: WatermarkRuntimeConfig) -> None:
        self.config = WatermarkConfig(dict(config_dict))
        self.runtime_config = runtime_config
        self.model = runtime_config.model
        self.tokenizer = runtime_config.tokenizer
        self.device = runtime_config.device
        self.context_length = int(config_dict.get('context_length', config_dict.get('prefix_length', 5)))
        self.p_threshold = float(config_dict.get('p_threshold', 0.0005))
        if not 0 < self.p_threshold < 1:
            raise ValueError('UW p_threshold must be between 0 and 1.')
        if str(config_dict.get('type', 'delta')).lower() != 'delta':
            raise ValueError('This UW backend supports delta-reweight only.')
        key = config_dict.get('private_key', config_dict.get('hash_key', 42))
        self.logits_processor = DeltaReweightProcessor(
            private_key=str(key).encode('utf-8'), context_length=self.context_length,
        )

    def __call__(self, prompt_token_ids, past_token_ids=None, scores=None):
        if scores is None:
            scores = past_token_ids
            context = prompt_token_ids
        else:
            context = [*prompt_token_ids, *past_token_ids]
        ids = torch.as_tensor(context, dtype=torch.long, device=scores.device).unsqueeze(0)
        batched = scores.unsqueeze(0) if scores.ndim == 1 else scores
        result = self.logits_processor(ids, batched)
        return result[0] if scores.ndim == 1 else result

    def _generate(self, prompt: str, *, watermarked: bool, streamer=None) -> str:
        if self.tokenizer.pad_token_id is None:
            self.tokenizer.pad_token = self.tokenizer.eos_token
            self.tokenizer.pad_token_id = self.tokenizer.eos_token_id
        inputs = self.tokenizer(prompt, return_tensors='pt').to(self.device)
        self.logits_processor.reset()
        kwargs = {
            'max_new_tokens': int(self.runtime_config.max_new_tokens),
            'min_new_tokens': 0,
            'do_sample': True,
            'num_beams': 1,
            'top_k': 0,
            'top_p': 1.0,
            'temperature': 1.0,
            'no_repeat_ngram_size': 0,
            'pad_token_id': self.tokenizer.pad_token_id,
        }
        if watermarked:
            kwargs['logits_processor'] = [self.logits_processor]
        if streamer is not None:
            kwargs['streamer'] = streamer
        with torch.no_grad():
            output_ids = self.model.generate(**inputs, **kwargs)
        completion = slice_completion(
            output_ids, int(inputs['input_ids'].shape[-1]), self.tokenizer,
            skip_special_tokens=True,
        )
        self.logits_processor.reset()
        return prompt + completion

    def generate_watermarked_text(self, prompt: str, *, streamer=None, **_: Any) -> str:
        return self._generate(prompt, watermarked=True, streamer=streamer)

    def generate_unwatermarked_text(self, prompt: str, **_: Any) -> str:
        return self._generate(prompt, watermarked=False)

    def detect_watermark(self, text: str, *, prompt: str | None = None, **_: Any) -> dict[str, Any]:
        if not prompt:
            return {
                'is_watermarked': False, 'score': None, 'num_tokens_scored': 0,
                'reason': 'UW likelihood-ratio detection requires the original prompt.',
            }
        prompt_ids = self.tokenizer(prompt)['input_ids']
        text_ids = self.tokenizer(text, add_special_tokens=False)['input_ids']
        if not text_ids:
            return {'is_watermarked': False, 'score': None, 'num_tokens_scored': 0,
                    'reason': 'No completion tokens to score.'}
        all_ids = prompt_ids + text_ids
        input_ids = torch.tensor([all_ids[:-1]], dtype=torch.long, device=self.device)
        with torch.no_grad():
            logits = self.model(input_ids=input_ids, use_cache=False).logits[0]

        history: set[bytes] = set()
        contributions: list[float] = []
        matched_count = 0
        scored_count = 0
        for index, target in enumerate(text_ids):
            position = len(prompt_ids) + index
            context = all_ids[:position]
            if len(context) < self.context_length:
                contributions.append(0.0)
                continue
            code = self.logits_processor.context_code(context)
            if code in history:
                contributions.append(0.0)
                continue
            history.add(code)
            scored_count += 1
            probabilities = torch.softmax(logits[position - 1].float(), dim=-1)
            selected = self.logits_processor.selected_token(
                logits[position - 1], self.logits_processor.code_value(code),
            )
            probability = max(float(probabilities[selected].item()), 1e-30)
            matched = int(target) == selected
            matched_count += int(matched)
            contributions.append(bounded_log_e_increment(probability, matched))

        if not scored_count:
            return {'is_watermarked': False, 'score': None, 'num_tokens_scored': 0,
                    'reason': 'No eligible UW contexts to score.',
                    'token_evidence': contributions}
        score = sum(contributions)
        p_value = min(1.0, math.exp(-score))
        return {
            'is_watermarked': p_value < self.p_threshold,
            'score': score,
            'score_kind': 'sum',
            'num_tokens_scored': scored_count,
            'positive_fraction': matched_count / scored_count,
            'green_fraction': None,
            'p_value': p_value,
            'p_threshold': self.p_threshold,
            'threshold': -math.log(self.p_threshold),
            'token_evidence': contributions,
            'detector': 'marksec_uw_bounded_evalue',
        }
