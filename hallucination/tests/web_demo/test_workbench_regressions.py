"""Regression tests for the end-to-end workbench audit (no downloaded weights)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

WEB = Path(__file__).resolve().parents[2] / "web_demo"
sys.path.insert(0, str(WEB))

import real_backend  # noqa: E402
import server  # noqa: E402


def test_byte_split_token_marks_reconstruct_decoded_text():
    import worker

    class Tokenizer:
        def convert_tokens_to_string(self, tokens):
            return {1: "�", 2: "鲸"}[len(tokens)]

    pieces = worker._display_tokens(SimpleNamespace(tokenizer=Tokenizer()), ["raw-byte-1", "raw-byte-2"])
    assert pieces == ["", "鲸"]
    assert "".join(pieces) == "鲸"


def test_mtp_metric_uses_decoded_token_text():
    import worker

    evidence = {
        "prompt": "p", "response": "蓝", "model": "", "dtype": "auto", "token_ids": [1],
        "tokens": ["èĵĿ"], "display_tokens": ["蓝"], "token_logprobs": [-2.0],
        "top_logprob_entries": [[[1, "蓝", -2.0], [2, "a", -3.0]]],
        "token_is_special": [False],
    }
    payload = worker.action_detect_whitebox(SimpleNamespace(cfg={}), {
        "prompt": "p", "response": "蓝", "method": "mtp", "generation_evidence": evidence,
    })
    assert payload["intermediates"]["raw"]["min_token"] == "蓝"
    assert payload["compare"]["cards"][0]["metrics"][0]["value"] == "蓝"


@pytest.mark.parametrize("method", ["mtp", "lntp", "token_entropy"])
def test_whitebox_scores_saved_answer_without_loading_model(method):
    import worker

    def detect(response, logprob, candidates):
        evidence = {
            "prompt": "same prompt", "response": response, "model": "fake-model", "dtype": "auto",
            "token_ids": [1], "tokens": [response], "display_tokens": [response],
            "token_logprobs": [logprob], "top_logprob_entries": [candidates],
            "token_is_special": [False],
        }
        return worker.action_detect_whitebox(SimpleNamespace(cfg={"model": "fake-model"}), {
            "prompt": "same prompt", "response": response, "method": method,
            "generation_evidence": evidence,
        })

    first = detect("first", -0.1, [[1, "first", -0.1], [2, "other", -3.0]])
    second = detect("second", -2.0, [[1, "first", -0.69], [2, "other", -0.69]])
    assert first["response"] == "first"
    assert second["response"] == "second"
    assert first["final"]["risk"] != second["final"]["risk"]


def test_stream_generation_returns_reusable_whitebox_evidence(monkeypatch):
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    import worker

    class Streamer:
        def __init__(self, *args, **kwargs):
            pass

        def __iter__(self):
            return iter(["蓝"])

    class Tokenizer:
        all_special_ids = []

        def __call__(self, *args, **kwargs):
            return {"input_ids": torch.tensor([[10]])}

        def decode(self, token_ids, **kwargs):
            return {0: "a", 1: "蓝", 2: "b"}[int(token_ids[0])]

        def convert_ids_to_tokens(self, token_ids, **kwargs):
            return [self.decode([token_id]) for token_id in token_ids]

        def convert_tokens_to_string(self, tokens):
            return "".join(tokens)

    class Model:
        def generate(self, **kwargs):
            return SimpleNamespace(
                sequences=torch.tensor([[10, 1]]),
                scores=[torch.tensor([[0.0, 2.0, 1.0]])],
            )

    monkeypatch.setattr(transformers, "TextIteratorStreamer", Streamer)
    backend = SimpleNamespace(
        tokenizer=Tokenizer(), model=Model(), device="cpu",
        _move_batch_to_device=lambda batch, device: batch,
    )
    chunks = list(worker.action_generate_stream(
        SimpleNamespace(backend=backend, cfg={"model": "fake-model", "dtype": "auto"}),
        {"prompt": "p"},
    ))
    evidence = chunks[-1]["evidence"]
    assert chunks[0] == {"token": "蓝"}
    assert evidence["response"] == "蓝"
    assert evidence["token_ids"] == [1]
    assert evidence["display_tokens"] == ["蓝"]
    assert len(evidence["top_logprob_entries"][0]) == 3


def test_config_forwards_seed_and_preserves_zero(monkeypatch):
    manager = real_backend.RealModelManager()
    monkeypatch.setattr(server, "REAL", manager)
    for seed in (42, 0):
        result = server.handle_real("config", {"model": "local-model", "seed": seed})
        assert result["seed"] == seed
        assert manager._model_cfg()["seed"] == seed


def test_detect_preserves_layer_zero(monkeypatch):
    captured = {}

    def detect(prompt, method, **kwargs):
        captured.update(kwargs)
        return {}

    monkeypatch.setattr(server, "REAL", SimpleNamespace(detect_whitebox=detect))
    server.handle_real(
        "detect",
        {
            "task": "whitebox",
            "method": "eigenscore",
            "prompt": "hello",
            "params": {"hidden_state_layer": 0},
        },
    )
    assert captured["hidden_state_layer"] == 0


def test_whitebox_route_forwards_selected_response_and_evidence(monkeypatch):
    captured = {}

    def detect(prompt, method, **kwargs):
        captured.update({"prompt": prompt, "method": method, **kwargs})
        return {}

    monkeypatch.setattr(server, "REAL", SimpleNamespace(detect_whitebox=detect))
    server.handle_real("detect", {
        "task": "whitebox", "method": "mtp", "prompt": "question",
        "response": "selected answer", "generation_key": "saved-key",
    })
    assert captured["prompt"] == "question"
    assert captured["response"] == "selected answer"
    assert captured["generation_key"] == "saved-key"


def test_streaming_generation_error_finishes_instead_of_hanging(monkeypatch):
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    import worker

    real_streamer = transformers.TextIteratorStreamer
    # A deadline makes the original bug fail, rather than hanging the test suite.
    monkeypatch.setattr(
        transformers,
        "TextIteratorStreamer",
        lambda *a, **kw: real_streamer(*a, timeout=0.2, **kw),
    )

    class Tokenizer:
        def __call__(self, *args, **kwargs):
            return {"input_ids": torch.tensor([[1, 2]])}

        def decode(self, *args, **kwargs):
            return ""

    class Model:
        def generate(self, **kwargs):
            raise RuntimeError("intentional generation failure")

    backend = worker.HuggingFaceWhiteBoxBackend(Model(), Tokenizer(), device="cpu")
    with pytest.raises(RuntimeError, match="intentional generation failure"):
        list(
            worker.action_generate_stream(
                SimpleNamespace(backend=backend), {"prompt": "hello"}
            )
        )


def test_workbench_applies_chat_template_but_preserves_user_prompt(monkeypatch):
    pytest.importorskip("torch")
    import worker

    calls = []

    class Tokenizer:
        chat_template = "present"

        def apply_chat_template(self, messages, **kwargs):
            assert kwargs == {"tokenize": False, "add_generation_prompt": True}
            return f"USER:{messages[0]['content']} ASSISTANT:"

    def generate(self, prompt, **kwargs):
        calls.append(prompt)
        return SimpleNamespace(prompt=prompt)

    monkeypatch.setattr(
        worker.HuggingFaceWhiteBoxBackend, "generate_with_scores", generate
    )
    backend = worker.WorkbenchBackend(object(), Tokenizer(), device="cpu")
    result = backend.generate_with_scores("hello")
    assert calls == ["USER:hello ASSISTANT:"]
    assert result.prompt == "hello"


def test_workbench_logprobs_use_the_matching_chat_format(monkeypatch):
    pytest.importorskip("torch")
    import worker

    calls = []

    class Tokenizer:
        chat_template = "present"

        def apply_chat_template(self, messages, **kwargs):
            return f"USER:{messages[0]['content']} ASSISTANT:"

        def __call__(self, prompt, return_tensors=None):
            calls.append(prompt)
            raise RuntimeError("stop before the forward pass")

    backend = worker.WorkbenchBackend(object(), Tokenizer(), device="cpu")
    with pytest.raises(RuntimeError, match="stop before"):
        backend.next_token_logprobs("hello", [" A", " B"])
    assert calls == ["USER:hello ASSISTANT:"]


@pytest.mark.parametrize("method", ["dola", "iti", "cad", "cove"])
def test_mitigation_uses_the_matching_chat_format(monkeypatch, method):
    pytest.importorskip("torch")
    import worker

    import hallucination.mitigation

    captured = {}

    class Tokenizer:
        chat_template = "present"

        def apply_chat_template(self, messages, **kwargs):
            return f"USER:{messages[0]['content']} ASSISTANT:"

    class Mitigator:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def mitigate(self, prompt, **kwargs):
            captured["prompt"] = prompt
            return SimpleNamespace(
                method=method, baseline="base", response="answer", trace={}, warnings=[]
            )

    monkeypatch.setattr(hallucination.mitigation, "Mitigator", Mitigator)
    ctx = SimpleNamespace(
        backend=SimpleNamespace(tokenizer=Tokenizer(), device="cpu"),
        engine=object(),
        cfg={"model": "test", "seed": 42},
    )
    worker.action_mitigate(ctx, {"method": method, "prompt": "hello"})
    assert captured["seed"] == 42
    if method in {"dola", "iti"}:
        assert captured["prompt"] == "USER:hello ASSISTANT:"
    else:
        assert captured["prompt"] == "hello"
    if method == "cad":
        assert captured["context_template"] == "chat"


def test_standalone_model_inventory_only_lists_complete_models(models_root, make_snapshot):
    good = make_snapshot("complete")
    (models_root / "incomplete").mkdir()
    make_snapshot("org/broken", weights=False)  # 中断的下载不进下拉
    nested = make_snapshot("org/nested")  # 各章下载到的 models/<org>/<name>
    assert server.local_models() == [
        {"name": "complete", "path": str(good.resolve())},
        {"name": "org/nested", "path": str(nested.resolve())},
    ]


def test_standalone_device_inventory_and_cpu_fallback(monkeypatch):
    monkeypatch.setattr(
        server.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(stdout="3, Test GPU, 1234, 4321\n"),
    )
    assert server.devices()["gpus"] == [
        {
            "index": 3,
            "name": "Test GPU",
            "memory_free_mb": 1234,
            "memory_total_mb": 4321,
        }
    ]

    def missing(*args, **kwargs):
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(server.subprocess, "run", missing)
    assert server.devices() == {"gpus": []}


def test_probe_paths_resolve_against_toolkit_root():
    import worker

    root = Path(worker.__file__).resolve().parents[1]
    assert worker._toolkit_path("runs/iti_probe.json") == root / "runs" / "iti_probe.json"
    absolute = Path("/tmp/probe.json")
    assert worker._toolkit_path(str(absolute)) == absolute


def test_mitigate_normalizes_relative_probe_path(monkeypatch):
    import worker

    import hallucination.mitigation as mitigation_pkg

    captured: dict[str, object] = {}

    class FakeMitigator:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def mitigate(self, *args, **kwargs):
            return SimpleNamespace(
                method="cad", baseline=None, response="ok", trace={}, warnings=[]
            )

    monkeypatch.setattr(mitigation_pkg, "Mitigator", FakeMitigator)
    ctx = SimpleNamespace(
        backend=SimpleNamespace(device="cpu"),
        cfg={"model": "fake-model", "seed": 0},
        engine=object(),
    )
    out = worker.action_mitigate(
        ctx, {"method": "cad", "prompt": "hello", "probe": "runs/iti_probe.json"}
    )
    root = Path(worker.__file__).resolve().parents[1]
    assert captured["probe"] == str(root / "runs/iti_probe.json")
    assert out["mitigated"] == "ok"


def test_mitigate_returns_the_preset_shaped_result_boxes(monkeypatch):
    """mitigate 接口返回与预设结果同构的展示数据：compare（基线 / 缓解后输出对照）、
    token_marks（逐词元标注，来自 trace 的逐步对照）、viz（过程步骤块）。"""
    import worker

    import hallucination.mitigation as mitigation_pkg

    class WordTokenizer:
        vocabulary = ["Blue", "whales", "eat", "krill", "fish", "."]

        def __call__(self, text, add_special_tokens=False):
            return {"input_ids": [self.vocabulary.index(word) for word in text.split()]}

        def convert_ids_to_tokens(self, ids, skip_special_tokens=False):
            return [self.vocabulary[value] for value in ids]

        def convert_tokens_to_string(self, tokens):
            return " ".join(tokens)

    words = WordTokenizer.vocabulary
    # 第 4 个词元：成熟层 argmax 是 "fish"，层间对比改选了 "krill"
    steps = [
        {
            "step": index, "premature_layer": 16, "jsd": 0.1, "layer_scores": {16: 0.1},
            "chosen_token": word, "chosen_text": words[word],
            "baseline_token": 4 if index == 3 else word,
            "baseline_text": words[4] if index == 3 else words[word],
        }
        for index, word in enumerate([0, 1, 2, 3, 5])
    ]

    class FakeMitigator:
        def __init__(self, **kwargs):
            pass

        def mitigate(self, *args, **kwargs):
            return SimpleNamespace(
                method="dola", baseline="Blue whales eat fish .", response="Blue whales eat krill .",
                trace={"mature_layer": 32, "candidate_premature_layers": [16], "relative_top": 0.1,
                       "steps": steps},
                warnings=["w"], cost={"latency_seconds": 0.2, "baseline": {"latency_seconds": 0.1}},
            )

    monkeypatch.setattr(mitigation_pkg, "Mitigator", FakeMitigator)
    ctx = SimpleNamespace(
        backend=SimpleNamespace(tokenizer=WordTokenizer(), device="cpu"),
        engine=object(),
        cfg={"model": "fake-model", "seed": 0},
    )
    out = worker.action_mitigate(ctx, {"method": "dola", "prompt": "hello"})
    assert [card["title"] for card in out["compare"]["cards"]] == ["原输出 · 基线解码", "缓解后输出"]
    assert out["compare"]["cards"][0]["verdict"] == "常规解码，共 5 个词元，用时 0.1 秒"
    assert out["compare"]["cards"][1]["verdict"] == "层间对比在 1 / 5 步改选了词元"
    marks = out["token_marks"]["mitigated"]["tokens"]
    assert [token["text"] for token in marks] == ["Blue", " whales", " eat", " krill", " ."]
    assert [token["cls"] for token in marks] == ["neutral", "neutral", "neutral", "good", "neutral"]
    assert marks[3]["tip"] == '层间对比选中（基线会选“fish”）'
    assert [block["type"] for block in out["viz"]] == [
        "text-view", "logit-table", "layer-curve", "logit-table", "steps-table"
    ]
    assert out["cost"] == {"latency_seconds": 0.2, "baseline": {"latency_seconds": 0.1}}


def test_mitigate_names_special_tokens_in_the_trace(monkeypatch):
    """结束符在 trace 里 decode 出来是空串：过程表格的最后一行显示词表里的写法（如 <eos>），而不是空白格；
    词元 id 不变。"""
    import worker

    import hallucination.mitigation as mitigation_pkg

    class Tokenizer:
        names = ["<s>", "a", "b", "<eos>"]

        def __call__(self, text, add_special_tokens=False):
            return {"input_ids": [self.names.index(word) for word in text.split()]}

        def convert_ids_to_tokens(self, ids, skip_special_tokens=False):
            return [self.names[value] for value in ids]

        def convert_tokens_to_string(self, tokens):
            return " ".join(tokens)

    steps = [
        {"step": 0, "chosen_token": 1, "chosen_text": "a", "context_top": 1, "context_top_text": "a",
         "no_context_top": 1, "no_context_top_text": "a"},
        {"step": 1, "chosen_token": 3, "chosen_text": "", "context_top": 3, "context_top_text": "",
         "no_context_top": 2, "no_context_top_text": "b"},
    ]

    class FakeMitigator:
        def __init__(self, **kwargs):
            pass

        def mitigate(self, *args, **kwargs):
            return SimpleNamespace(
                method="cad", baseline="a b", response="a",
                trace={"alpha": 0.5, "filter_top_p": 1.0, "context_prompt": "c\n\nq",
                       "no_context_prompt": "q", "finish_reason": "eos", "steps": steps},
                warnings=[], cost={},
            )

    monkeypatch.setattr(mitigation_pkg, "Mitigator", FakeMitigator)
    ctx = SimpleNamespace(
        backend=SimpleNamespace(tokenizer=Tokenizer(), device="cpu"),
        engine=object(),
        cfg={"model": "fake-model", "seed": 0},
    )
    out = worker.action_mitigate(ctx, {"method": "cad", "prompt": "q"})
    assert [step["chosen_text"] for step in out["trace"]["steps"]] == ["a", "<eos>"]
    assert out["trace"]["steps"][1]["context_top_text"] == "<eos>"
    assert out["trace"]["steps"][1]["no_context_top_text"] == "b"        # 有文本的词元不动
    assert out["trace"]["steps"][1]["chosen_token"] == 3
    assert out["viz"][4]["rows"][-1][:3] == ["2", "<eos>", "0.000"]
    # 结束符不进入输出文本：逐词元对照只看正文的那一步
    assert out["compare"]["cards"][1]["verdict"] == "上下文对比在 0 / 1 步改选了词元（α = 0.5）"
    assert [token["cls"] for token in out["token_marks"]["mitigated"]["tokens"]] == ["neutral"]


def test_resolve_hidden_layer_choices():
    import worker

    class Config:
        num_hidden_layers = 30

    class Backend:
        model = SimpleNamespace(config=Config())

    assert worker._resolve_hidden_layer(Backend(), "last") == -1
    assert worker._resolve_hidden_layer(Backend(), "second_last") == -2
    assert worker._resolve_hidden_layer(Backend(), "middle") == 15
    assert worker._resolve_hidden_layer(Backend(), -999) == 15
    assert worker._resolve_hidden_layer(Backend(), "-2") == -2
    assert worker._resolve_hidden_layer(Backend(), 0) == 0


def test_load_evidence_corpus_supports_jsonl_and_csv(tmp_path):
    import worker

    jsonl = tmp_path / "evidence.jsonl"
    jsonl.write_text(
        '{"title": "t1", "text": "s1"}\n{"title": "t2", "content": "s2"}\n',
        encoding="utf-8",
    )
    documents = worker._load_evidence_corpus(jsonl)
    assert [(item.title, item.snippet) for item in documents] == [("t1", "s1"), ("t2", "s2")]

    csv_path = tmp_path / "evidence.csv"
    csv_path.write_text("title,text\nt3,s3\n", encoding="utf-8")
    documents = worker._load_evidence_corpus(csv_path)
    assert [(item.title, item.snippet) for item in documents] == [("t3", "s3")]

    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n", encoding="utf-8")
    with pytest.raises(worker.RealBackendError):
        worker._load_evidence_corpus(empty)


def test_bundled_teaching_evidence_corpus_loads():
    import worker

    root = Path(worker.__file__).resolve().parents[1]
    documents = worker._load_evidence_corpus(root / "examples/data/teaching_evidence.jsonl")
    assert len(documents) >= 20
    assert any("磷虾" in (item.snippet or "") for item in documents)
    assert any(item.metadata == {} for item in documents)


def test_live_p_true_reads_official_a_logprob_from_the_main_model():
    """实时 P(True)：主模型直接给 " A" 的词元概率，只读 " A"、不做 A/B 归一化，也不退回文字判定。"""
    import math

    import worker

    class Backend:
        prompts = []

        def next_token_logprobs(self, prompt, candidates):
            self.prompts.append(prompt)
            def logprob(candidate):
                # True 一侧几种写法里 " True" 最大；两侧概率之和大于 1，若做 A/B 归一化会得到 0.4
                if candidate == " True":
                    return math.log(0.6)
                return math.log(0.4 if candidate in {" A", "A", "True"} else 0.9)

            return {candidate: logprob(candidate) for candidate in candidates}

        def generate(self, *args, **kwargs):  # pragma: no cover - must not be called
            raise AssertionError("P(True) must read logprobs, not generate text")

    backend = Backend()
    ctx = worker.WorkerContext({}, backend=backend)
    payload = worker.action_detect_blackbox(
        ctx,
        {"prompt": "Q?", "response": "A.", "method": "p_true", "samples": ["s1", "s2"]},
    )
    raw = payload["intermediates"]["raw"]
    assert raw["method"] == "logprob"
    assert raw["normalize_ab"] is False
    assert payload["final"]["score"] == 0.6
    assert payload["final"]["risk"] == pytest.approx(0.4, abs=1e-4)
    assert "The possible answer is:" in backend.prompts[0]
    # 不采样：即使带了 samples 也不写进提示词
    assert "Brainstormed" not in backend.prompts[0]
    assert [block["type"] for block in payload["viz"]] == ["prompt-view", "logit-table", "formula"]
    # 同一侧几种写法里取 logprob 最大的词元，过程展示跟着显示实际读取的那一个
    assert payload["viz"][2]["lines"][0] == r"$P(\mathrm{True}) = \exp\big(\log p(\text{“ True”})\big) = \exp(-0.511) = 0.600$"
