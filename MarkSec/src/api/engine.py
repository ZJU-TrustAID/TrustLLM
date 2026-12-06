from __future__ import annotations

import time
import uuid
import random
import tempfile
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

from dotenv import load_dotenv
from src.model_paths import has_safetensors, use_default_hf_endpoint

# Load any configured mirror first; Transformers reads HF_ENDPOINT at import time.
load_dotenv()
use_default_hf_endpoint()

import numpy as np
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, TextStreamer

from src.attack.llmp.llmp import LLMParaphraseAttack, LLMParaphraseConfig
from src.watermark import load_watermark
from .settings import Settings
from src.util.env import resolve_model_path


class CallbackTextStreamer(TextStreamer):
    """Emit decoded text directly from the actual generation loop."""

    def __init__(self, tokenizer, emit):
        super().__init__(tokenizer, skip_prompt=True, skip_special_tokens=True)
        self.emit = emit

    def on_finalized_text(self, text, stream_end=False):
        if text:
            self.emit({'type': 'delta', 'text': text})


class ToolkitEngine:
    """Load one model for the lifetime of a worker or batch process.

    The interactive LLMP route reuses the generation model to fit small hosts.
    Benchmark threat-model selection remains in the original experiment runner.
    """

    def __init__(self, settings: Settings, *, model=None, tokenizer=None):
        self.settings = settings
        self.model = model
        self.tokenizer = tokenizer
        self.lock = Lock()
        self.device = settings.device

    def _load(self):
        if self.model is not None and self.tokenizer is not None:
            self.device = str(self.model.device)
            return
        device = self.settings.device
        if device == 'auto':
            device = 'cpu'
            if torch.cuda.is_available():
                free = [torch.cuda.mem_get_info(i)[0] for i in range(torch.cuda.device_count())]
                device = f'cuda:{max(range(len(free)), key=free.__getitem__)}'
        if device.startswith('cuda') and not torch.cuda.is_available():
            raise RuntimeError('The configured CUDA device is unavailable.')
        if device.startswith('cuda'):
            torch.cuda.set_device(torch.device(device))
        dtype = (self.settings.dtype or 'auto').lower()
        if dtype in ('auto', ''):
            torch_dtype = torch.float16 if device.startswith('cuda') else torch.float32
        elif dtype in ('float16', 'bfloat16', 'float32'):
            # float16 compute is unsupported on CPU; keep float32 there.
            torch_dtype = getattr(torch, dtype) if device.startswith('cuda') else torch.float32
        else:
            raise RuntimeError(f"Unsupported dtype: {self.settings.dtype!r} (use auto/float16/bfloat16/float32).")
        model_path = getattr(self, 'resolved_model_id', None) or resolve_model_path(
            self.settings.model_id, revision=self.settings.model_revision,
        )
        options = {'local_files_only': self.settings.local_files_only, 'trust_remote_code': False}
        tokenizer = AutoTokenizer.from_pretrained(model_path, **options)
        model = AutoModelForCausalLM.from_pretrained(
            model_path,
            use_safetensors=has_safetensors(Path(model_path)),
            torch_dtype=torch_dtype,
            **options,
        ).to(device).eval()
        if tokenizer.pad_token_id is None:
            tokenizer.pad_token = tokenizer.eos_token
        self.model, self.tokenizer, self.device = model, tokenizer, device

    def capabilities(self):
        return {
            'mode': 'live',
            'model': self.settings.model_id,
            'model_revision': self.settings.model_revision,
            'model_loaded': self.model is not None,
            'watermarks': ['KGW', 'Unigram', 'SynthID', 'UW'],
            'attacks': ['none', 'LLMP', 'SIRA', 'SA'],
            'attack_compatibility': {'SA': ['KGW', 'Unigram']},
            'max_new_tokens': 512,
            'description': 'Real generation, MarkSec LLMP rewriting, and watermark detection.',
        }

    def _watermark(self, name: str, max_new_tokens: int, *, gamma: float = 0.5,
                   delta: float = 2.0, z_threshold: float | None = None,
                   ngram_len: int = 5, context_length: int = 5,
                   p_threshold: float = 0.0005):
        threshold = z_threshold if z_threshold is not None else (3.0 if name == 'SynthID' else 4.0)
        overrides = {'z_threshold': threshold}
        if name == 'SynthID':
            overrides['ngram_len'] = ngram_len
        elif name == 'UW':
            overrides = {
                'type': 'delta', 'context_length': context_length,
                'p_threshold': p_threshold, 'private_key': self.settings.uw_key,
            }
        else:
            overrides.update(gamma=gamma, delta=delta)
        return load_watermark(
            algorithm_name=name, algorithm_config_path=None,
            model=self.model, tokenizer=self.tokenizer, device=self.device,
            max_new_tokens=max_new_tokens, min_new_tokens=min(16, max_new_tokens),
            config_overrides=overrides,
        )

    def _format_prompt(self, prompt: str):
        if getattr(self.tokenizer, 'chat_template', None):
            return self.tokenizer.apply_chat_template(
                [{'role': 'user', 'content': prompt}],
                tokenize=False, add_generation_prompt=True,
            )
        return prompt

    def _check_context(self, text: str, new_tokens: int):
        limit = int(getattr(self.model.config, 'max_position_embeddings', 2048))
        count = len(self.tokenizer(text)['input_ids'])
        if count + new_tokens > limit:
            raise ValueError(f'Input and output exceed the model context limit ({limit} tokens).')

    def _variant(self, text: str, watermark, *, attacked: bool,
                 prompt_for_detection: str | None = None):
        uw = watermark.config.config_dict['algorithm_name'] in ('UW', 'Unbiased')
        detection = watermark.detect_watermark(text, prompt=prompt_for_detection) if uw else watermark.detect_watermark(text)
        ids = self.tokenizer(text, add_special_tokens=False)['input_ids']
        synthid = watermark.config.config_dict['algorithm_name'] == 'SynthID'
        evidence = watermark.synthid_token_evidence(ids) if synthid else None
        uw_evidence = detection.get('token_evidence', []) if uw else []
        processor = watermark.logits_processor if not (synthid or uw) else None
        width = int(watermark.config.config_dict.get('prefix_length', 1))
        tokens = []
        # Preserve tokenizer offsets and whitespace rather than inserting spaces
        # between subword tokens in the browser.
        encoded = self.tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
        cursor = 0
        for position, (token_id, (_start, end)) in enumerate(zip(ids, encoded['offset_mapping'])):
            label = 'neutral'
            detail = evidence[position] if evidence is not None else None
            if uw:
                value = uw_evidence[position] if position < len(uw_evidence) else 0.0
                label = 'positive' if value > 0 else 'negative' if value < 0 else 'neutral'
                detail = {'evidence': value}
            elif detail is not None:
                if detail['mask_reason'] == 'context':
                    label = 'neutral'
                elif detail['masked']:
                    label = 'masked'
                else:
                    label = 'positive' if detail['mean_g'] > 0.5 else 'negative'
            elif position >= width:
                if hasattr(processor, 'token_is_green'):
                    green = processor.token_is_green(ids[:position], token_id)
                else:
                    context = torch.tensor(ids[:position], dtype=torch.long, device=self.device)
                    green_ids = processor._get_greenlist_ids(context)
                    green = bool((green_ids == token_id).any().item())
                label = 'green' if green else 'red'
            end = max(cursor, end)
            tokens.append({
                'text': text[cursor:end], 'label': label, 'token_id': token_id,
                'position': position, **(detail or {}),
            })
            cursor = end
        if cursor < len(text):
            tokens.append({'text': text[cursor:], 'label': 'neutral', 'position': len(ids)})
        return {
            'label': 'Attacked' if attacked else 'Watermarked',
            'description': 'MarkSec LLMP model rewrite.' if attacked else 'Fresh model generation with watermark logits processing.',
            'text': text, 'tokens': tokens, 'token_spacing': 'verbatim',
            'detection': {
                'z_score': None if uw else detection.get('score'),
                'score_value': detection.get('score') if uw else None,
                'score_kind': 'sum' if uw else 'z',
                'green_fraction': detection.get('green_fraction'),
                'positive_fraction': detection.get('positive_fraction'),
                'mean_g': detection.get('mean_g'),
                'p_value': detection.get('p_value'),
                'p_threshold': detection.get('p_threshold'),
                'num_scored_tokens': detection['num_tokens_scored'],
                'is_watermarked': detection['is_watermarked'],
                'threshold': detection.get('threshold', 4.0),
                'reason': detection.get('reason'),
            },
            **({'attack_method': 'LLMP'} if attacked else {}),
        }

    def _scrub_text(self, *, text: str, prompt: str, formatted: str, watermark: str,
                    watermark_runtime, max_new_tokens: int, attack: str,
                    attack_temperature: float = 0.7, attack_top_p: float = 0.9,
                    attack_max_new_tokens: int | None = None,
                    self_information_threshold: float = 30, k_top_tokens: int = 10,
                    alpha_smoothness: float = 1, confidence_norm_samples: int = 32,
                    on_event=None):
        if attack not in ('LLMP', 'SIRA', 'SA'):
            raise ValueError(f'Unsupported interactive attack: {attack}')
        if attack == 'SA' and watermark not in ('KGW', 'Unigram'):
            raise ValueError('SA 当前交互实现支持 KGW / Unigram，请更换水印或擦除方法。')
        emit = on_event or (lambda event: None)
        rewrite_tokens = attack_max_new_tokens if attack_max_new_tokens is not None else max_new_tokens
        emit({'type': 'status', 'phase': 'erasing', 'method': attack})
        if attack == 'LLMP':
            config_path = Path(__file__).resolve().parent / 'static' / 'LLMP.json'
            attack_config = LLMParaphraseConfig(
                str(config_path),
                generation_config={
                    'max_new_tokens': rewrite_tokens,
                    'min_new_tokens': min(16, rewrite_tokens),
                    'do_sample': True, 'temperature': attack_temperature,
                    'top_p': attack_top_p,
                },
            )
            rewrite_prompt = attack_config.prompt_template.format(text=text, prompt=prompt)
            self._check_context(self._format_prompt(rewrite_prompt), rewrite_tokens)
            rewriter = LLMParaphraseAttack(config=attack_config, base_model=self.model, tokenizer=self.tokenizer)
            rewritten = rewriter.edit(text, prompt=prompt)
        elif attack == 'SIRA':
            from src.attack.sira.sira import SIRAConfig, SIRAAttack
            if not getattr(self.tokenizer, 'chat_template', None):
                raise ValueError('SIRA 需要支持聊天模板的指令模型。')
            config = SIRAConfig(
                str(Path(__file__).parent / 'static' / 'SIRA.json'),
                self_information_threshold=self_information_threshold,
                generation_config={'max_new_tokens': rewrite_tokens, 'do_sample': False},
            )
            rewriter = SIRAAttack(config, self.device, watermark_runtime, self.model, self.tokenizer)
            rewriter.prepare()
            rewritten = rewriter.edit(text, prompt=prompt)
        else:
            from src.attack.smoothing.smoothing import SmoothingConfig, SmoothingAttack
            config = SmoothingConfig(
                str(Path(__file__).parent / 'static' / 'SA.json'),
                watermark_name=watermark, watermark_type='distortionary',
                gamma_wm=watermark_runtime.config.config_dict.get('gamma', 0.5),
                delta_wm=watermark_runtime.config.config_dict.get('delta', 2.0),
                k_top_tokens=k_top_tokens, alpha_smoothness=alpha_smoothness,
                confidence_norm_samples_N=confidence_norm_samples,
                max_new_tokens=max_new_tokens, device=self.device,
            )
            oracle = SimpleNamespace(config=SimpleNamespace(
                vocab_size=self.model.config.vocab_size, generation_model=self.model),
                logits_processor=watermark_runtime.logits_processor)
            eraser = SmoothingAttack(config, watermark_model=oracle,
                                     watermark_tokenizer=self.tokenizer, ref_model=self.model)
            with tempfile.TemporaryDirectory(prefix='marksec-sa-') as cache:
                eraser.output_dir = cache
                eraser.prepare()
                rewritten = eraser.edit(text, prompt=formatted)
        if not rewritten.strip():
            raise RuntimeError(f'{attack} returned an empty completion.')
        emit({'type': 'status', 'phase': 'detecting'})
        variant = self._variant(rewritten, watermark_runtime, attacked=True, prompt_for_detection=formatted)
        variant.update(attack_method=attack)
        if attack == 'SIRA':
            variant.update(description='SIRA 自信息分析与两阶段改写（共享生成模型）。')
        elif attack == 'SA':
            variant.update(description='SA 概率平滑再采样（共享参考模型）。')
        return variant

    def attack(self, *, text: str, prompt: str, watermark: str, max_new_tokens: int,
               seed: int, attack: str, gamma: float = 0.5, delta: float = 2.0,
               z_threshold: float | None = None, ngram_len: int = 5,
               context_length: int = 5, p_threshold: float = 0.0005,
               attack_temperature: float = 0.7, attack_top_p: float = 0.9,
               attack_max_new_tokens: int | None = None,
               self_information_threshold: float = 30, k_top_tokens: int = 10,
               alpha_smoothness: float = 1, confidence_norm_samples: int = 32):
        if not text.strip():
            raise ValueError('A generated dialogue is required before scrubbing.')
        if attack not in ('LLMP', 'SIRA', 'SA'):
            raise ValueError(f'Unsupported interactive attack: {attack}')
        if attack == 'SA' and watermark not in ('KGW', 'Unigram'):
            raise ValueError('SA 当前交互实现支持 KGW / Unigram，请更换水印或擦除方法。')
        self._load()
        formatted = self._format_prompt(prompt)
        self._check_context(formatted + text, 0)
        wm = self._watermark(watermark, max_new_tokens, gamma=gamma, delta=delta,
                             z_threshold=z_threshold, ngram_len=ngram_len,
                             context_length=context_length, p_threshold=p_threshold)
        devices = [torch.device(self.device).index or 0] if self.device.startswith('cuda') else []
        with torch.random.fork_rng(devices=devices):
            torch.manual_seed(seed)
            random.seed(seed)
            np.random.seed(seed)
            return self._scrub_text(
                text=text, prompt=prompt, formatted=formatted, watermark=watermark,
                watermark_runtime=wm, max_new_tokens=max_new_tokens, attack=attack,
                attack_temperature=attack_temperature, attack_top_p=attack_top_p,
                attack_max_new_tokens=attack_max_new_tokens,
                self_information_threshold=self_information_threshold,
                k_top_tokens=k_top_tokens, alpha_smoothness=alpha_smoothness,
                confidence_norm_samples=confidence_norm_samples,
            )

    def run(self, *, prompt: str, watermark: str, max_new_tokens: int, seed: int,
            attack: str = 'LLMP', gamma: float = 0.5, delta: float = 2.0,
            z_threshold: float | None = None, ngram_len: int = 5,
            context_length: int = 5, p_threshold: float = 0.0005,
            attack_temperature: float = 0.7,
            attack_top_p: float = 0.9, attack_max_new_tokens: int | None = None,
            self_information_threshold: float = 30, k_top_tokens: int = 10,
            alpha_smoothness: float = 1, confidence_norm_samples: int = 32,
            on_event=None):
        if attack not in ('none', 'LLMP', 'SIRA', 'SA'):
            raise ValueError(f'Unsupported interactive attack: {attack}')
        if attack == 'SA' and watermark not in ('KGW', 'Unigram'):
            raise ValueError('SA 当前交互实现支持 KGW / Unigram，请更换水印或擦除方法。')
        emit = on_event or (lambda event: None)
        emit({'type': 'status', 'phase': 'loading'})
        self._load()
        start = time.monotonic()
        formatted = self._format_prompt(prompt)
        self._check_context(formatted, max_new_tokens)
        rewrite_tokens = attack_max_new_tokens if attack_max_new_tokens is not None else max_new_tokens
        wm = self._watermark(watermark, max_new_tokens, gamma=gamma, delta=delta,
                             z_threshold=z_threshold, ngram_len=ngram_len,
                             context_length=context_length, p_threshold=p_threshold)
        # The HTTP layer serializes access; fork_rng restores process RNG state.
        devices = [torch.device(self.device).index or 0] if self.device.startswith('cuda') else []
        with torch.random.fork_rng(devices=devices):
            torch.manual_seed(seed)
            random.seed(seed)
            np.random.seed(seed)
            emit({'type': 'status', 'phase': 'generating'})
            streamer = CallbackTextStreamer(self.tokenizer, emit) if on_event else None
            generated = wm.generate_watermarked_text(formatted, streamer=streamer)[len(formatted):]
            if watermark != 'UW':
                generated = generated.strip()
            if not generated.strip():
                raise RuntimeError('The model returned an empty completion.')
            emit({'type': 'answer', 'text': generated})
            emit({'type': 'status', 'phase': 'detecting'})
            variants = [self._variant(generated, wm, attacked=False,
                                      prompt_for_detection=formatted)]
            if attack != 'none':
                variants.append(self._scrub_text(
                    text=generated, prompt=prompt, formatted=formatted, watermark=watermark,
                    watermark_runtime=wm, max_new_tokens=max_new_tokens, attack=attack,
                    attack_temperature=attack_temperature, attack_top_p=attack_top_p,
                    attack_max_new_tokens=attack_max_new_tokens,
                    self_information_threshold=self_information_threshold,
                    k_top_tokens=k_top_tokens, alpha_smoothness=alpha_smoothness,
                    confidence_norm_samples=confidence_norm_samples, on_event=emit,
                ))
        return {
            'id': str(uuid.uuid4()), 'mode': 'live',
            'title': f'{watermark} watermark' + (f' vs {attack}' if attack != 'none' else ''),
            'description': 'Computed by MarkSec for this request.',
            'prompt': prompt, 'model': self.settings.model_id,
            'watermark': ({
                'type': 'SynthID', 'ngram_len': ngram_len,
                'depth': len(wm.watermarking_config.keys),
                'z_threshold': wm.config.config_dict['z_threshold'],
            } if watermark == 'SynthID' else {
                'type': 'UW', 'scheme': 'δ-reweight',
                'context_length': context_length, 'p_threshold': p_threshold,
            } if watermark == 'UW' else {
                'type': watermark, 'gamma': gamma, 'delta': delta,
                'z_threshold': wm.config.config_dict['z_threshold'],
                'prefix_length': 1 if watermark == 'KGW' else 0,
            }),
            'attack': {'type': attack, **({
                'temperature': attack_temperature, 'top_p': attack_top_p,
                'max_new_tokens': rewrite_tokens,
            } if attack == 'LLMP' else {
                'self_information_threshold': self_information_threshold, 'max_new_tokens': rewrite_tokens,
            } if attack == 'SIRA' else {
                'k_top_tokens': k_top_tokens, 'alpha_smoothness': alpha_smoothness,
                'confidence_norm_samples': confidence_norm_samples,
            } if attack == 'SA' else {})},
            'variants': variants,
            'provenance': {
                'backend': 'transformers', 'device': str(next(self.model.parameters()).device), 'seed': seed,
                'requested_device': self.settings.device,
                'dtype': str(next(self.model.parameters()).dtype),
                'model_revision': getattr(self.model.config, '_commit_hash', None) or self.settings.model_revision,
                'attack': 'MarkSec LLMP (shared generation model)' if attack == 'LLMP' else attack,
                'elapsed_seconds': round(time.monotonic() - start, 3),
            },
        }

    def detect(self, *, text: str, watermark: str, prompt: str | None = None,
               gamma: float = 0.5,
               delta: float = 2.0, z_threshold: float | None = None,
               ngram_len: int = 5, context_length: int = 5,
               p_threshold: float = 0.0005):
        if watermark == 'UW' and not prompt:
            raise ValueError('UW detection requires the original prompt.')
        self._load()
        formatted = self._format_prompt(prompt) if prompt else None
        self._check_context((formatted or '') + text, 0)
        return {'mode': 'live', 'model': self.settings.model_id,
                'watermark': watermark,
                'variant': self._variant(text, self._watermark(
                    watermark, 16, gamma=gamma, delta=delta,
                    z_threshold=z_threshold, ngram_len=ngram_len,
                    context_length=context_length, p_threshold=p_threshold,
                ), attacked=False, prompt_for_detection=formatted)}
