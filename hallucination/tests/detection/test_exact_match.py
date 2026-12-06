from hallucination.detection.blackbox.exact_match import (
    ExactMatchConsistencyScorer,
)
from hallucination.detection.core.results import DetectionExample


def test_exact_match_consistency_uses_samples_only():
    example = DetectionExample(response="softmax", samples=["Softmax!", "sigmoid"])
    result = ExactMatchConsistencyScorer().score(example)
    assert result.score == 0.5


def test_exact_match_consistency_reports_the_strings_it_compared():
    """A process view shows what the comparison really looked at: the normalized strings."""
    example = DetectionExample(response="softmax", samples=["Softmax!", "sigmoid"])
    raw = ExactMatchConsistencyScorer().score(example).raw
    assert raw["prepared_response"] == "softmax"
    assert raw["prepared_samples"] == ["softmax", "sigmoid"]
    assert raw["matches"] == [1, 0]

    strict = ExactMatchConsistencyScorer(normalize=False).score(example).raw
    assert strict["normalized"] is False
    assert strict["prepared_samples"] == ["Softmax!", "sigmoid"]
    assert strict["matches"] == [0, 0]
