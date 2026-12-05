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
