import math

import pytest

from hallucination.detection.blackbox.selfcheck_bertscore import (
    SelfCheckBERTScoreScorer,
)
from hallucination.detection.blackbox.selfcheck_ngram import SelfCheckNgramScorer
from hallucination.detection.core.results import DetectionExample


def test_selfcheck_ngram_assigns_lower_risk_to_seen_text():
    example = DetectionExample(response="blue whale", samples=["blue whale", "blue whale"])
    scorer = SelfCheckNgramScorer()
    seen, unseen = scorer.score_sentences(example, ["blue whale", "red fox"])
    assert seen.risk < unseen.risk
    assert seen.raw["n"] == 1


def test_selfcheck_bertscore_uses_best_sentence_in_each_sample():
    def similarity(candidates, references):
        assert references == ["target", "target"]
        return [0.2, 0.9]

    example = DetectionExample(response="target", samples=["weak. strong."])
    result = SelfCheckBERTScoreScorer(similarity).score_sentences(example, ["target"])[0]
    assert result.score == 0.9
    assert result.raw["matches"][0]["matched_sentence"] == "strong."


def test_selfcheck_ngram_reports_each_lookup_and_the_corpus():
    """A process view shows the per-n-gram counts behind a sentence score and the corpus they come from."""
    example = DetectionExample(response="blue whale", samples=["blue whale", "blue whale"])
    scorer = SelfCheckNgramScorer()
    seen, unseen = scorer.score_sentences(example, ["blue whale", "red fox"])
    assert seen.raw["corpus"] == {"passages": 3, "total_ngrams": 6, "vocabulary_size": 2}
    assert [(item["ngram"], item["count"]) for item in seen.raw["token_details"]] == [("blue", 3), ("whale", 3)]
    assert seen.raw["token_details"][0]["probability"] == pytest.approx(3 / 6)
    assert seen.raw["token_details"][0]["neg_logprob"] == pytest.approx(-math.log(3 / 6))
    # an unseen n-gram gets the floor, the same value the sentence score is computed from
    fox = unseen.raw["token_details"][0]
    assert (fox["ngram"], fox["count"]) == ("red", 0)
    assert fox["probability"] == pytest.approx(scorer.unseen_floor)
    assert fox["neg_logprob"] == pytest.approx(-math.log(scorer.unseen_floor))


def test_selfcheck_bertscore_reports_how_each_sample_was_split():
    def similarity(candidates, references):
        return [0.2, 0.9]

    example = DetectionExample(response="target", samples=["weak. strong.", ""])
    result = SelfCheckBERTScoreScorer(similarity).score_sentences(example, ["target"])[0]
    assert result.raw["sample_sentences"] == [["weak.", "strong."], []]
