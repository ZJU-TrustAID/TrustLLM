# -*- coding: utf-8 -*-
"""章节前端服务测试（离线）：normalize/build_config 规则 + HTTP 端点契约。"""
import json
import threading
import urllib.error
import urllib.request
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest

from serve import server as srv


@pytest.fixture()
def http():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _get(base, path):
    try:
        with urllib.request.urlopen(base + path) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, {}


def _post(base, path, payload):
    req = urllib.request.Request(
        base + path, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


# ---------------------------------------------------------------- normalize
def test_normalize_local_model(tmp_path):
    model_dir = tmp_path / "m"
    model_dir.mkdir()
    (model_dir / "config.json").write_text("{}", encoding="utf-8")
    runtime = srv.normalize_runtime({"offline": True,
                                     "model": {"name": str(model_dir),
                                               "device": "cpu", "dtype": "float32"}})
    assert runtime["model"]["name"] == str(model_dir)
    assert runtime["offline"] is True
    assert runtime["model"]["optimizer"] == "adamw"


def test_normalize_hf_repo_allows_first_run_download(monkeypatch):
    from datamark import model_paths
    monkeypatch.setattr(model_paths, "local_snapshot", lambda name: None)
    runtime = srv.normalize_runtime(
        {"offline": True,
         "model": {"name": "ExampleOrg/Model", "device": "cuda:2"}})
    assert runtime["offline"] is False
    assert runtime["model"]["name"] == "ExampleOrg/Model"
    assert runtime["model"]["device"] == "cuda:2"
    assert runtime["model"]["dtype"] == srv.runtime_meta()["model"]["dtype"]


def test_normalize_hf_repo_uses_complete_snapshot(tmp_path, monkeypatch):
    from datamark import model_paths
    monkeypatch.setattr(model_paths, "local_snapshot", lambda name: tmp_path)
    runtime = srv.normalize_runtime({"model": {"name": "ExampleOrg/Model"}})
    assert runtime["offline"] is True
    assert runtime["model"]["name"] == str(tmp_path)


def test_explicit_local_source_does_not_accept_repository_id():
    with pytest.raises(ValueError, match="模型目录"):
        srv.normalize_runtime({"model": {"name": "ExampleOrg/Model", "source": "local_path"}})


def test_normalize_bad_device():
    with pytest.raises(ValueError, match="设备"):
        srv.normalize_runtime({"offline": False,
                               "model": {"name": "HuggingFaceTB/SmolLM2-135M-Instruct",
                                         "device": "tpu"}})


def test_normalize_token_statistics_forces_full():
    runtime = srv.normalize_runtime(
        {"offline": False, "model": {"name": "HuggingFaceTB/SmolLM2-135M-Instruct",
                                     "device": "cpu", "finetune": "lora"}},
        method="token_statistics")
    assert runtime["model"]["finetune"] == "full"
    assert "全参数微调" in runtime["note"]
    assert runtime["model"]["optimizer"] == "adamw8bit"


# ------------------------------------------------------------ build_config
def test_build_config_applies_runtime_and_overrides(tmp_path):
    model_dir = tmp_path / "m"
    model_dir.mkdir()
    (model_dir / "config.json").write_text("{}", encoding="utf-8")
    runtime = srv.normalize_runtime(
        {"offline": True, "hf_home": "work/hf_cache",
         "model": {"name": str(model_dir), "device": "cuda:1", "dtype": "bfloat16",
                   "finetune": "lora", "lora_r": 8, "lora_alpha": 16}},
        method="canary_memory")
    cfg = srv.build_config("canary_memory", seed=11,
                           overrides={"epochs": 5, "repeats": 2, "evil_key": 1},
                           runtime=runtime)
    assert cfg["seed"] == 11
    assert cfg["model"]["name"] == str(model_dir)
    assert cfg["model"]["device"] == "cuda:1"
    assert cfg["model"]["lora_r"] == 8
    assert cfg["model"]["local_files_only"] is True
    assert cfg["methods"]["canary_memory"]["epochs"] == 5
    assert cfg["methods"]["canary_memory"]["repeats"] == 2
    assert "evil_key" not in cfg["methods"]["canary_memory"]   # 白名单之外被丢弃


def test_build_config_radio_for_token_statistics():
    cfg = srv.build_config("token_statistics", seed=1, overrides={})
    radio = json.loads(srv.RADIO_CONFIG.read_text(encoding="utf-8"))
    assert cfg["methods"]["token_statistics"]["enabled"] is True
    # radio 配置的分布统计参数被带上（与独立实验台同一份）
    assert cfg["methods"]["token_statistics"].get("n_watermarked_texts") == \
        radio["methods"]["token_statistics"].get("n_watermarked_texts")


# -------------------------------------------------------------------- HTTP
def test_child_env_cuda_handling(monkeypatch):
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    env = srv.child_env({"cuda_visible_devices": "", "offline": False})
    assert "CUDA_VISIBLE_DEVICES" not in env      # 空值不再写入（会隐藏全部 GPU）
    assert env["HF_HUB_OFFLINE"] == "0"
    env = srv.child_env({"cuda_visible_devices": "2", "offline": True})
    assert env["CUDA_VISIBLE_DEVICES"] == "2"
    assert env["HF_HUB_OFFLINE"] == "1"


def test_health(http):
    status, payload = _get(http, "/api/health")
    assert status == 200
    assert payload["status"] == "ok"
    assert "model" in payload and "device" in payload


def test_index_and_static(http):
    class StylesheetLinks(HTMLParser):
        def __init__(self):
            super().__init__()
            self.hrefs = []
            self.scripts = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "link" and attrs.get("rel") == "stylesheet":
                self.hrefs.append(attrs["href"])
            if tag == "script" and attrs.get("src"):
                self.scripts.append(attrs["src"])

    with urllib.request.urlopen(http + "/") as resp:
        html = resp.read().decode("utf-8")
    assert "DataMark · 数据集水印工作台" in html
    assert 'id="mode-demo"' in html and 'aria-controls="preset-app"' in html
    assert 'id="mode-live"' in html and 'aria-controls="live-app"' in html
    assert 'id="preset-app"' in html
    assert 'id="live-app" class="tut-shell" hidden' in html
    links = StylesheetLinks()
    links.feed(html)
    scripts = [urlsplit(src).path for src in links.scripts]
    assert {"static/results.js", "static/methods.js", "static/app.js", "static/preset.js"} <= set(scripts)
    assert scripts.index("static/methods.js") < scripts.index("static/app.js")
    assert scripts.index("static/methods.js") < scripts.index("static/preset.js")
    assert scripts.index("static/results.js") < scripts.index("static/app.js")
    assert scripts.index("static/results.js") < scripts.index("static/preset.js")
    assert all(not urlsplit(src).scheme and not urlsplit(src).netloc for src in links.scripts)
    stylesheets = {}
    for href in links.hrefs:
        parsed = urlsplit(href)
        assert not parsed.scheme and not parsed.netloc
        assert parsed.path.startswith("static/")       # 保留 Hub 代理所需的相对路径
        stylesheets[parsed.path] = href
    assert {"static/styles.css", "static/preset.css", "static/methods.css"} <= stylesheets.keys()
    # Fetch the exact URL emitted by the page, including its cache query.
    with urllib.request.urlopen(http + "/" + stylesheets["static/styles.css"]) as resp:
        css = resp.read()
        assert css == (srv.STATIC / "styles.css").read_bytes()
        assert b"--green:" in css
    status, _ = _get(http, "/static/nope.js")
    assert status == 404


def test_meta(http):
    status, meta = _get(http, "/api/meta")
    assert status == 200
    try:
        from datamark.real.methods import REAL_METHODS  # noqa: F401
        available = True
    except ImportError:
        available = False
    if available:
        assert len(meta["methods"]) == 5
        canary = meta["methods"]["canary_memory"]
        assert canary["family"] == "内容记忆型"
        assert "epochs" in canary["allowed"]
        stamp = meta["methods"]["version_pair"]
        assert "private_versions" in stamp["allowed"]
        assert stamp["defaults"]["private_versions"] == 3
    else:
        assert "error" in meta        # torch 缺失时给出说明而不是 500


@pytest.mark.parametrize("count", [1, 3, 5])
def test_stamp_private_versions_pass_through_both_servers(count):
    from toolkit_server import make_config

    for build in (srv.build_config, make_config):
        cfg = build("version_pair", 42, {"private_versions": count, "delta": 0.8})
        assert cfg["methods"]["version_pair"]["private_versions"] == count
        assert cfg["methods"]["version_pair"]["delta"] == 0.8


@pytest.mark.parametrize("count", [0, -1, 1.5, True, float("nan"), float("inf")])
def test_stamp_private_versions_invalid_count_rejected(count):
    from toolkit_server import make_config

    for build in (srv.build_config, make_config):
        with pytest.raises(ValueError, match="私藏改写数量"):
            build("version_pair", 42, {"private_versions": count})


def test_model_options_include_installed_checkpoints_only(tmp_path, monkeypatch):
    from datamark import model_paths

    shared = tmp_path / "models"
    default = shared / "Qwen3.5-9B"
    sharded = shared / "Qwen" / "Qwen2.5-7B-Instruct"
    missing = shared / "Org" / "Incomplete"
    embedding = shared / "bge-small-zh-v1.5"
    radio_model = tmp_path / "radio" / "Qwen3.5-4B"
    for model in (default, sharded, missing, embedding, radio_model):
        model.mkdir(parents=True)
        architecture = "BertModel" if model == embedding else "Qwen2ForCausalLM"
        (model / "config.json").write_text(json.dumps({"architectures": [architecture]}))
        (model / "tokenizer_config.json").write_text("{}")
        (model / "tokenizer.json").write_text('{"model": {}}')
    for model in (default, embedding, radio_model):
        (model / "model.safetensors").write_bytes(b"weight")
    for model in (sharded, missing):
        (model / "model.safetensors.index.json").write_text(
            '{"weight_map": {"layer": "shard.safetensors"}}')
    (sharded / "shard.safetensors").write_bytes(b"weight")
    radio_config = tmp_path / "radio-config.json"
    radio_config.write_text(json.dumps({"model": {"name": str(radio_model)}}))
    monkeypatch.setattr(model_paths, "default_models_root", lambda: shared)
    monkeypatch.setattr(srv, "RADIO_CONFIG", radio_config)
    monkeypatch.setattr(srv, "BASE_CONFIG", radio_config)
    monkeypatch.setitem(srv.HUB_CFG, "model", str(default))
    assert srv.model_options() == [
        {"name": str(sharded), "label": "Qwen/Qwen2.5-7B-Instruct"},
        {"name": str(default), "label": default.name},
        {"name": str(radio_model), "label": radio_model.name},
    ]


def test_unknown_method_rejected(http):
    status, payload = _post(http, "/api/run", {"method": "nope", "fraction": 0.5})
    assert status == 400
    assert "未知方法" in payload["error"]


def test_doublei_default_threshold_and_verification_capacity():
    from toolkit_server import make_config

    for build in (srv.build_config, make_config):
        config = build("trigger_behavior", 42, {"n_verify_docs": 100})
        assert config["audit"]["fpr"] == 1e-8
        assert config["methods"]["trigger_behavior"]["n_verify_docs"] == 100
        assert build("trigger_behavior", 42, {}, alpha=0.005)["audit"]["fpr"] == 0.005
        for value in (0, 1875, 2.5, True, float("nan")):
            with pytest.raises(ValueError, match="验证题数"):
                build("trigger_behavior", 42, {"n_verify_docs": value})


def test_run_busy_409(http):
    class RunningProcess:
        def poll(self):
            return None

    fake = {"id": "fake", "method": "canary_memory", "fraction": 0.5, "seed": 1,
            "status": "running", "started": 0.0,
            "out_dir": srv.RUNS / "fake", "log_file": srv.RUNS / "fake.log",
            "proc": RunningProcess(), "command": "", "runtime": {}}
    srv.JOBS[fake["id"]] = fake
    try:
        status, payload = _post(http, "/api/run",
                                {"method": "canary_memory", "fraction": 0.5})
        assert status == 409
        assert payload["active"] == "fake"
    finally:
        srv.JOBS.pop(fake["id"], None)


def test_job_lookup(http):
    status, _ = _get(http, "/api/job?id=missing")
    assert status == 404
    status, _ = _get(http, "/api/job/missing/report")
    assert status == 404
