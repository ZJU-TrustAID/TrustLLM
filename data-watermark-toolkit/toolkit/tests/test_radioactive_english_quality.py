"""English rewrite checks without a checkpoint or a GPU."""

from types import SimpleNamespace

import pytest

from datamark.real.lm import GenerationOutput, TrainableLM
from datamark.real.maryland import PROTOCOL_VERSION
from datamark.real.radioactive import RadioactiveMethod


SOURCE = ("Early on Monday, Mr. Bennet walked 3 miles to the village to deliver the invitation. "
          "He told Jane to wait by the gate until he came home.")
REWRITE = ("Mr. Bennet set out on Monday morning and covered 3 miles on foot, taking the invitation into town. "
           "Until his return, he asked Jane to stay beside the gate.")
PROMPT = ("Retell the following passage in contemporary English, preserving every event and name. "
          "Rewrite the narration and dialogue using new wording and sentence structures. "
          "Keep the order of events and all numbers. Output only the complete retelling.\n\n")
CONFIG = {"_language": "en", "_seed": 42, "max_new_tokens": 320, "gamma": .25, "delta": 3, "window_k": 2}


def generated(text, reason="eos", count=90):
    return GenerationOutput(text, tuple(range(count)), reason)


class Teacher:
    def __init__(self, *outputs):
        self.outputs = iter(outputs)
        self.calls = []

    def generate(self, prompt, **kwargs):
        self.calls.append((prompt, kwargs))
        return next(self.outputs)

    @staticmethod
    def encode(text):
        return list(text.encode())


def rewrite(model, source=SOURCE, **config):
    return RadioactiveMethod()._rewrite({"doc_id": "book-example", "text": source}, 2, {**CONFIG, **config}, model)


def test_retries_capped_copy_and_commentary_then_records_a_valid_rewrite():
    teacher = Teacher(generated(REWRITE, "length", 320), generated(SOURCE),
                      generated(REWRITE + " Wait, if the prompt text says so."), generated(REWRITE))
    messages = []
    record = rewrite(teacher, _log_fn=messages.append)
    assert record["text"] == REWRITE
    assert record["token_count"] == len(REWRITE.encode())
    assert record["quality"]["generated_tokens"] == 90
    assert record["quality"]["stop_reason"] == "eos"
    assert 0 <= record["quality"]["word_sequence_similarity"] < .90
    rejected = record["quality"]["rejected_attempts"]
    assert [item["stop_reason"] for item in rejected] == ["length", "eos", "eos"]
    assert [item["generated_tokens"] for item in rejected] == [320, 90, 90]
    assert [message.split("未通过：")[1][:-1] for message in messages] == [item["reason"] for item in rejected]
    for attempt, (prompt, kwargs) in enumerate(teacher.calls):
        assert prompt == PROMPT + SOURCE
        assert kwargs["return_details"] is True
        assert kwargs["seed"] == teacher.calls[0][1]["seed"] + attempt
        assert kwargs["watermark_scheme"] == PROTOCOL_VERSION
        assert kwargs["gamma"] == .25 and kwargs["delta"] == 3 and kwargs["window_k"] == 2
    assert record["seed"] == teacher.calls[-1][1]["seed"]


@pytest.mark.parametrize(("invalid", "reason"), [
    (REWRITE.replace("3 miles", "4 miles"), "数字"),
    (REWRITE.replace("3 miles", "3 kilometers"), "计量单位"),
    (REWRITE.replace("Mr. Bennet", "Mr. Dashwood"), "姓名"),
    ("Mr. Bennet walked 3 miles.", "正文显著缩短"),
    (REWRITE.rstrip("."), "正文未完整结束"),
])
def test_bounded_failure_reports_the_reason(invalid, reason):
    teacher = Teacher(*(generated(invalid) for _ in range(6)))
    with pytest.raises(ValueError, match=reason):
        rewrite(teacher)
    assert len(teacher.calls) == 6


def test_repeated_passage_inside_the_length_range_is_rejected():
    sentence = "After a long conversation she set the letter down and went into the empty hallway."
    source = " ".join([SOURCE, sentence, "Jane decided to remain inside the house with her sister."])
    repeated = " ".join([REWRITE, sentence, sentence])
    teacher = Teacher(*(generated(repeated) for _ in range(6)))
    with pytest.raises(ValueError, match="重复段落"):
        rewrite(teacher, source)


def test_gutenberg_double_hyphens_do_not_extend_the_title_name():
    source = SOURCE.replace("Mr. Bennet walked", "Mr. Bennet--without delay--walked")
    teacher = Teacher(generated(REWRITE))
    assert rewrite(teacher, source)["text"] == REWRITE


def test_preserves_possessive_apostrophes_and_internal_name_hyphens():
    source = SOURCE.replace("Mr. Bennet walked", "Mr. O’Neill‑Smith’s servant walked")
    new = REWRITE.replace("Mr. Bennet", "Mr. O'Neill-Smith's servant")
    assert rewrite(Teacher(generated(new)), source)["text"] == new
    missing = new.replace("O'Neill-Smith's", "O'Neill's")
    with pytest.raises(ValueError, match="姓名"):
        rewrite(Teacher(*(generated(missing) for _ in range(6))), source)


@pytest.mark.parametrize("output", ["Fitzwilliam Darcy.", "Signed, Fitzwilliam Darcy.", "“FITZWILLIAM DARCY.”"])
def test_standalone_signature_can_preserve_only_the_original_name(output):
    record = rewrite(Teacher(generated(output)), "“FITZWILLIAM DARCY.”")
    assert record["text"] == output
    assert record["quality"]["signature_only"] is True


def test_standalone_signature_still_rejects_a_different_name():
    teacher = Teacher(*(generated("Signed, Charles Bingley.") for _ in range(6)))
    with pytest.raises(ValueError, match="独立署名"):
        rewrite(teacher, "“FITZWILLIAM DARCY.”")


def test_chinese_still_requests_and_records_a_plain_string():
    teacher = Teacher("近岸本次调查确定水温是 18℃。")
    record = rewrite(teacher, "近岸本次测量的水温为 18℃。", _language="zh")
    assert teacher.calls[0][0].startswith("请逐条忠实改写")
    assert "return_details" not in teacher.calls[0][1]
    assert "quality" not in record
    assert record["validation"] == "numeric_unit_checks_only; entities_and_semantics_unverified"


def test_default_generation_result_and_actual_end_at_token_cap():
    torch = pytest.importorskip("torch")

    class Batch(dict):
        def to(self, device):
            return self

    class Tokenizer:
        eos_token_id = 42

        def __call__(self, prompt, **kwargs):
            return Batch(input_ids=torch.tensor([[8, 9]]))

        def decode(self, ids, **kwargs):
            assert list(ids) == [11, 12] or list(ids) == [11, 77]
            return "Ends with a period."

    lm = TrainableLM.__new__(TrainableLM)
    lm.torch = torch
    lm.device = "cpu"
    lm.tokenizer = Tokenizer()
    lm.model = SimpleNamespace(eval=lambda: None, config=SimpleNamespace(),
                               generation_config=SimpleNamespace(eos_token_id=[42, 77]))
    lm.model.generate = lambda **kwargs: torch.tensor([[8, 9, 11, 12]])
    assert lm.generate("test", max_new_tokens=2) == "Ends with a period."
    assert lm.generate("test", max_new_tokens=2, return_details=True) == generated_result(12, "length")
    lm.model.generate = lambda **kwargs: torch.tensor([[8, 9, 11, 77]])
    assert lm.generate("test", max_new_tokens=2, return_details=True) == generated_result(77, "eos")


def generated_result(last_token, reason):
    return GenerationOutput("Ends with a period.", (11, last_token), reason)
