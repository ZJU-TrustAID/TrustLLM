"""worker 的模型来源解析（repo-root MODEL_SNAPSHOT.md）：本地路径原样加载，仓库 ID 落到 models/<org>/<name>。

不加载权重：``WorkbenchBackend`` / 辅助模型后端换成记录参数的假类。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("numpy")

import worker  # noqa: E402


class _FakeBackend:
    loaded: list[str] = []
    device = "cpu"

    @classmethod
    def from_pretrained(cls, source: str, **kwargs: Any) -> _FakeBackend:
        cls.loaded.append(source)
        return cls()

    def generate_with_scores(self, prompt: str, **kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(response="ok", token_ids=[1], tokens=["ok"], token_logprobs=[0.1], metadata={})


@pytest.fixture(autouse=True)
def _no_weights(monkeypatch):
    _FakeBackend.loaded = []
    monkeypatch.setattr(worker, "WorkbenchBackend", _FakeBackend)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """命中本地快照后绝不能再下载：任何下载尝试都让测试失败。"""
    import huggingface_hub

    def forbidden(**kwargs):
        raise AssertionError(f"snapshot_download must not be called: {kwargs}")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", forbidden)


def test_model_source_keeps_local_paths(make_snapshot) -> None:
    absolute = make_snapshot("my-model")
    assert worker._model_source(str(absolute)) == str(absolute)
    assert worker._model_source("models/my-model") == str(absolute)  # 相对路径按工具包根解析
    # 本地路径即使不存在也原样交给加载器报错，不会被当成仓库 ID 去下载
    assert worker._model_source("/data/elsewhere/not-there") == "/data/elsewhere/not-there"


def test_model_source_resolves_repo_to_local_snapshot(models_root, make_snapshot) -> None:
    snapshot = make_snapshot("org/model")
    assert worker._model_source("org/model") == str(snapshot.resolve())


def test_context_backend_loads_the_resolved_source(models_root, make_snapshot) -> None:
    make_snapshot("org/model")
    backend = worker.WorkerContext({"model": "org/model", "device": "cpu", "dtype": "auto"}).backend
    assert isinstance(backend, _FakeBackend)
    assert _FakeBackend.loaded == [str((models_root / "org" / "model").resolve())]


def test_judge_backend_resolves_repo_to_local_snapshot(make_snapshot) -> None:
    snapshot = make_snapshot("org/judge")
    judge = worker._JudgeBackend("org/judge", device="cpu", dtype="auto", max_new_tokens=16)
    assert judge.model_name == str(snapshot.resolve())


def test_aux_models_resolve_their_sources(models_root, make_snapshot, monkeypatch) -> None:
    make_snapshot("org/nli")
    make_snapshot("org/embed")
    created: dict[str, str] = {}
    monkeypatch.setattr(worker, "BidirectionalNLIBackend", lambda *, model_name, device: created.setdefault("nli", model_name))
    monkeypatch.setattr(
        worker, "SentenceTransformerEmbeddingBackend", lambda *, model_name, device: created.setdefault("embedding", model_name),
    )
    aux = worker.AuxModels(nli_source="org/nli", embedding_source="org/embed")
    aux.nli()
    aux.embedding()
    assert created == {
        "nli": str((models_root / "org" / "nli").resolve()),
        "embedding": str((models_root / "org" / "embed").resolve()),
    }


# -- 运行阶段提示：worker 写到协议流的状态块 {"status": {"id", "text", …}} -----------------

def _statuses(capsys) -> list[dict]:
    """worker 写到 stdout 的状态块。stdout 是协议流：每一行都必须是合法 JSON。"""
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    chunks = [json.loads(line) for line in lines]
    return [chunk["status"] for chunk in chunks if "status" in chunk]


def test_repo_model_reports_locating_reuse_loading_ready(models_root, make_snapshot, capsys) -> None:
    make_snapshot("org/model")
    backend = worker.WorkerContext({"model": "org/model", "device": "cpu", "dtype": "auto"}).backend
    assert isinstance(backend, _FakeBackend)
    assert [status["id"] for status in _statuses(capsys)] == ["locating", "local_model", "loading", "ready"]


def test_local_path_skips_the_locating_step(make_snapshot, capsys) -> None:
    absolute = make_snapshot("my-model")
    backend = worker.WorkerContext({"model": str(absolute), "device": "cpu", "dtype": "auto"}).backend
    assert isinstance(backend, _FakeBackend)
    assert [status["id"] for status in _statuses(capsys)] == ["loading", "ready"]


def test_download_reports_locating_downloaded_then_loading(models_root, make_snapshot, monkeypatch, capsys) -> None:
    import huggingface_hub

    from hallucination import model_paths

    def download(*, repo_id: str, revision: str, local_dir: str) -> str:
        return str(make_snapshot("org/model"))

    monkeypatch.setattr(huggingface_hub, "snapshot_download", download)
    monkeypatch.setattr(model_paths, "_repo_total_bytes", lambda repo_id, revision: 7)
    backend = worker.WorkerContext({"model": "org/model", "device": "cpu", "dtype": "auto"}).backend
    assert isinstance(backend, _FakeBackend)
    # 下载瞬间完成，中途的 downloading 块不一定来得及发；首尾两个阶段一定在
    assert [status["id"] for status in _statuses(capsys)] == ["locating", "downloaded", "loading", "ready"]


def test_status_text_follows_the_request_language(models_root, make_snapshot, capsys) -> None:
    import lang

    make_snapshot("org/model")
    lang.use_request_lang("en")
    backend = worker.WorkerContext({"model": "org/model", "device": "cpu", "dtype": "auto"}).backend
    assert isinstance(backend, _FakeBackend)
    texts = [status["text"] for status in _statuses(capsys)]
    assert texts[:3] == ["Locating model org/model…", "Using the copy already on disk", "Loading the model (cpu)…"]
    assert texts[3].startswith("Model ready (cpu")


def test_generating_reports_generating_and_keeps_status_out_of_the_result(models_root, make_snapshot, capsys) -> None:
    make_snapshot("org/model")
    chunks = list(worker.run_action("generate", {"prompt": "hi"}, {"model": "org/model", "device": "cpu"}))
    assert [status["id"] for status in _statuses(capsys)] == [
        "locating", "local_model", "loading", "ready", "generating",
    ]
    # run_action 的产出仍然只有最终结果块：状态块直接写协议流，不经过这里
    assert [chunk for chunk in chunks if chunk.get("ok") is True] == [
        {"ok": True, "result": chunks[-1]["result"]},
    ]
    assert chunks[-1]["result"]["response"] == "ok"


def test_download_progress_is_reported_with_human_readable_sizes(models_root, make_snapshot, monkeypatch, capsys) -> None:
    import time

    import huggingface_hub

    from hallucination import model_paths

    def download(*, repo_id: str, revision: str, local_dir: str) -> str:
        time.sleep(1.6)  # 下载持续一会儿，中途进度才有机会发出
        return str(make_snapshot("org/model"))

    monkeypatch.setattr(huggingface_hub, "snapshot_download", download)
    monkeypatch.setattr(model_paths, "_dir_size", lambda directory: 5 * 1024 ** 3)
    monkeypatch.setattr(model_paths, "_repo_total_bytes", lambda repo_id, revision: 20 * 1024 ** 3)
    backend = worker.WorkerContext({"model": "org/model", "device": "cpu", "dtype": "auto"}).backend
    assert isinstance(backend, _FakeBackend)
    statuses = _statuses(capsys)
    midway = [status for status in statuses if status["id"] == "downloading"]
    assert midway  # 每秒左右一条
    assert all(
        status["percent"] == 25 and status["text"] == "正在从 HuggingFace 下载模型… 5.0 GB / 20.0 GB（25%）"
        for status in midway
    )
    assert [status["id"] for status in statuses] == [
        "locating", *["downloading"] * len(midway), "downloaded", "loading", "ready",
    ]
    assert worker._format_bytes(512) == "512 B"


def test_aux_models_report_loading(monkeypatch, capsys) -> None:
    monkeypatch.setattr(worker, "_model_source", lambda raw: "/models/nli")
    monkeypatch.setattr(worker, "BidirectionalNLIBackend", lambda *, model_name, device: object())
    worker.AuxModels(nli_source="org/nli").nli()
    assert [status["id"] for status in _statuses(capsys)] == ["aux_nli"]


# -- 下载卡住 / 镜像 ------------------------------------------------------------------------

def test_download_with_no_data_after_twenty_seconds_says_so(models_root, make_snapshot, monkeypatch, capsys) -> None:
    import time

    import huggingface_hub

    def download(*, repo_id: str, revision: str, local_dir: str) -> str:
        time.sleep(2.3)  # 连接迟迟建不起来：前两秒一个字节都没落盘
        return str(make_snapshot("org/model"))

    monkeypatch.setattr(huggingface_hub, "snapshot_download", download)
    monkeypatch.setattr(worker, "_DOWNLOAD_STALL_SECONDS", 0.6)  # 进度约每秒一条，第二条就该报卡住
    monkeypatch.setattr(worker, "_DOWNLOAD_STARTED", {})
    backend = worker.WorkerContext({"model": "org/model", "device": "cpu", "dtype": "auto"}).backend
    assert isinstance(backend, _FakeBackend)
    texts = [status["text"] for status in _statuses(capsys) if status["id"] == "downloading"]
    assert texts[0] == "正在从 HuggingFace 下载模型… 已下载 0 B"
    assert texts[-1].startswith("正在从 HuggingFace 下载模型… 一直没有收到数据")
    assert any("HF_ENDPOINT" in text for text in texts)


def test_hf_mirror_is_the_default_endpoint(monkeypatch) -> None:
    import hallucination.model_paths as model_paths

    # 只在用户没有自己设置 HF_ENDPOINT 时生效；空值等于没设
    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    model_paths.use_default_hf_endpoint()
    assert os.environ["HF_ENDPOINT"] == "https://hf-mirror.com"
    monkeypatch.setenv("HF_ENDPOINT", "")
    model_paths.use_default_hf_endpoint()
    assert os.environ["HF_ENDPOINT"] == "https://hf-mirror.com"
    monkeypatch.setenv("HF_ENDPOINT", "https://user.example")
    model_paths.use_default_hf_endpoint()
    assert os.environ["HF_ENDPOINT"] == "https://user.example"
    # huggingface_hub 在导入时读取该变量：worker 与交互前端都在导入工具包之前设好它
    web_demo = Path(worker.__file__).resolve().parent
    for path, first_package_import in ((web_demo / "worker.py", "from lang import tr"), (web_demo / "server.py", "import catalog")):
        source = path.read_text(encoding="utf-8")
        assert source.index("use_default_hf_endpoint()") < source.index(first_package_import), path


def test_hub_adapter_sets_the_mirror_before_huggingface_hub_is_imported(tmp_path) -> None:
    web_demo = Path(worker.__file__).resolve().parent
    script = (
        "import os, sys\n"
        f"sys.path.insert(0, {str(web_demo.parent / 'src')!r})\n"
        "os.environ.pop('HF_ENDPOINT', None)\n"
        "import hallucination.hub_adapter\n"
        "assert os.environ['HF_ENDPOINT'] == 'https://hf-mirror.com'\n"
        "assert 'huggingface_hub' not in sys.modules  # 设好之前不能有人把它导进来\n"
    )
    subprocess.run([sys.executable, "-c", script], check=True, cwd=tmp_path)
