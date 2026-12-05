"""Choose English material for English datasets and preserve the existing Chinese default."""

import re


def corpus_language(documents):
    sample = " ".join(document["text"][:256] for document in documents[:8])
    han = len(re.findall(r"[\u3400-\u9fff]", sample))
    latin = len(re.findall(r"[A-Za-z]", sample))
    return "en" if latin >= 32 and latin > han * 4 else "zh"
