# Copyright (c) Meta Platforms, Inc. and affiliates. All rights reserved.
# Reference-derived portions are licensed under CC BY-NC 4.0, see LICENSE.radioactive.
"""Maryland KGW primitives matching the Radioactive reference hash protocol.

Based on facebookresearch/radioactive-watermark by Tom Sander, Pierre Fernandez,
Alain Durmus, Matthijs Douze and Teddy Furon, commit
19c6dc90e7a0dddb1a241b73e7fae708b68f024e (CC BY-NC 4.0).
Source https://github.com/facebookresearch/radioactive-watermark
License terms are preserved in LICENSE.radioactive next to this module.
Adaptations add a Hugging Face processor and dependency-free tail statistics.
The rolling hash and CPU randperm definition are reproduced here for compatibility.
This module is independent of the older hash-threshold KGW used by other methods.
"""

from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache


PROTOCOL_VERSION = "maryland-reading-v1"
SALT_KEY = 35317


def tokenizer_identity(tokenizer) -> dict:
    """Fingerprint the complete token-ID mapping and special-token definitions."""
    vocabulary = tokenizer.get_vocab()
    specials = sorted(set(int(value) for value in tokenizer.all_special_ids))
    special_tokens_map = dict(tokenizer.special_tokens_map)
    if "pad_token" not in special_tokens_map and "eos_token" in special_tokens_map:
        special_tokens_map["pad_token"] = special_tokens_map["eos_token"]
    payload = {"vocabulary": vocabulary, "special_token_ids": specials,
               "special_tokens_map": special_tokens_map}
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                            separators=(",", ":"), default=str).encode("utf-8")
    return {"vocab_size": int(tokenizer.vocab_size), "total_tokens": len(tokenizer),
            "vocabulary_sha256": hashlib.sha256(serialized).hexdigest(),
            "special_token_ids": specials,
            "tokenizer_class": type(tokenizer).__name__}


def window_seed(key: int, previous: tuple[int, ...], salt_key: int = SALT_KEY) -> int:
    seed = int(key)
    for token in previous:
        seed = (seed * int(salt_key) + int(token)) % (2 ** 64 - 1)
    return seed


@lru_cache(maxsize=32)
def green_ids(key: int, previous: tuple[int, ...], vocab_size: int,
              gamma: float = 0.25, salt_key: int = SALT_KEY):
    """Return the reference CPU permutation's first floor(gamma*V) IDs."""
    import torch

    generator = torch.Generator(device="cpu")
    generator.manual_seed(window_seed(key, previous, salt_key))
    return torch.randperm(int(vocab_size), generator=generator)[:int(gamma * vocab_size)]


def is_green(key: int, previous: tuple[int, ...], token: int,
             vocab_size: int, gamma: float = 0.25, salt_key: int = SALT_KEY) -> bool:
    return bool((green_ids(key, previous, vocab_size, gamma, salt_key) == int(token)).any())


class GreenListProcessor:
    """Hugging Face logits processor using the reference Maryland green list."""

    def __init__(self, key: int, vocab_size: int, gamma: float = 0.25,
                 delta: float = 3.0, window_k: int = 2,
                 salt_key: int = SALT_KEY):
        self.key = int(key)
        self.vocab_size = int(vocab_size)
        self.gamma = float(gamma)
        self.delta = float(delta)
        self.window_k = int(window_k)
        self.salt_key = int(salt_key)

    def __call__(self, input_ids, scores):
        for row in range(input_ids.shape[0]):
            previous = tuple(int(value) for value in input_ids[row, -self.window_k:].tolist())
            green = green_ids(self.key, previous, self.vocab_size,
                              self.gamma, self.salt_key).to(scores.device)
            scores[row, green] += self.delta
        return scores


def binomial_upper(green: int, count: int, gamma: float) -> dict:
    """Exact binomial upper tail with a finite log probability below float range.

    Sum decreasing PMF ratios from the nearer tail. This avoids the n<=1000
    normal approximation in the legacy statistics helper and needs no SciPy.
    """
    if count < 1 or not 0 <= green <= count or not 0 < gamma < 1:
        raise ValueError("二项检验需要有效样本和 0 < γ < 1。")
    if green == 0:
        return {"p": 1.0, "log10_p": 0.0}

    def log_mass(value):
        return (math.lgamma(count + 1) - math.lgamma(value + 1)
                - math.lgamma(count - value + 1) + value * math.log(gamma)
                + (count - value) * math.log1p(-gamma))

    weight = total = 1.0
    if green > count * gamma:
        for value in range(green, count):
            weight *= (count - value) / (value + 1) * gamma / (1 - gamma)
            total += weight
            if weight < total * 1e-15:
                break
        log_p = min(0.0, log_mass(green) + math.log(total))
    else:
        for value in range(green - 1, 0, -1):
            weight *= value / (count - value + 1) * (1 - gamma) / gamma
            total += weight
            if weight < total * 1e-15:
                break
        log_lower = min(0.0, log_mass(green - 1) + math.log(total))
        upper = -math.expm1(log_lower)
        log_p = math.log(upper) if upper > 0 else float("-inf")
    return {"p": math.exp(log_p), "log10_p": log_p / math.log(10)}
