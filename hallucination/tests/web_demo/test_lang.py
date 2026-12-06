"""语言解析与接口的双语行为（仓库根 ENGLISH_VERSION.md §3.1–§3.4）。

覆盖：请求语言的优先级（请求头 / 查询参数 / 请求体 / 环境变量 / 中文缺省）、
健康检查字段、校验项的稳定 id、lang=en 下接口返回英文且不含中文、
派发 worker 时把语言写进子进程环境、真实 HTTP 请求下查询参数不影响路由匹配。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

pytest.importorskip("numpy")  # server.py 顶层导入 real_backend（依赖 numpy）

WEB_DEMO = Path(__file__).resolve().parents[2] / "web_demo"
if str(WEB_DEMO) not in sys.path:
    sys.path.insert(0, str(WEB_DEMO))

import lang  # noqa: E402
import real_backend  # noqa: E402
import server  # noqa: E402

HAN = re.compile(r"[\u4e00-\u9fff]")
HEADERS = {"Content-Type": "application/json", lang.HEADER: "en"}


class _Headers(dict):
    """http.server 的 self.headers 子集：键不分大小写。"""

    def get(self, name, default=None):  # type: ignore[override]
        for key, value in self.items():
            if key.lower() == name.lower():
                return value
        return default


# -- 语言解析（§3.1） ------------------------------------------------------------
def test_language_precedence() -> None:
    assert lang.request_lang() == "zh"                                      # 什么都不带：中文
    assert lang.request_lang("lang=en") == "en"                             # 查询参数
    assert lang.request_lang("", _Headers({lang.HEADER: "en"})) == "en"     # 请求头
    assert lang.request_lang("", None, {"lang": "en"}) == "en"              # 请求体
    # 显式传入彼此之间：查询参数 > 请求头 > 请求体
    assert lang.request_lang("lang=zh", _Headers({lang.HEADER: "en"}), {"lang": "en"}) == "zh"
    assert lang.request_lang("", _Headers({lang.HEADER: "zh"}), {"lang": "en"}) == "zh"
    # 非法值跳过、继续看下一个来源；全部非法按中文
    assert lang.request_lang("lang=fr", _Headers({lang.HEADER: "en"})) == "en"
    assert lang.request_lang("lang=fr", _Headers({lang.HEADER: "xx"}), {"lang": 1}) == "zh"


def test_environment_language_is_the_fallback(monkeypatch) -> None:
    monkeypatch.setenv(lang.ENV_VAR, "en")
    assert lang.env_lang() == "en"
    assert lang.request_lang() == "en"                       # 部署默认英文：不带语言也返回英文
    assert lang.request_lang("lang=zh") == "zh"              # 显式中文仍然优先
    monkeypatch.setenv(lang.ENV_VAR, "klingon")
    assert lang.env_lang() == "zh"


def test_request_context_and_child_process_language() -> None:
    lang.use_request_lang("en")
    assert lang.current_lang() == "en"
    assert lang.lang_env() == {"TRUSTLLM_LANG": "en"}        # 派发子进程：带本次请求的语言
    assert lang.lang_env("zh") == {"TRUSTLLM_LANG": "zh"}
    lang.use_request_lang("klingon")
    assert lang.current_lang() == "zh"                       # 非法值按中文


def test_worker_subprocess_receives_request_language(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class _Stop(Exception):
        pass

    def fake_popen(command, **kwargs):
        captured.update(kwargs)
        raise _Stop()

    monkeypatch.setattr(real_backend.subprocess, "Popen", fake_popen)
    lang.use_request_lang("en")
    manager = real_backend.RealModelManager()
    with pytest.raises(_Stop):
        list(manager._worker_chunks("generate", {}))
    assert captured["env"][lang.ENV_VAR] == "en"
    assert "PATH" in captured["env"]                          # 继承原环境，只多一个变量


def test_messages_fallback_and_placeholders() -> None:
    lang.use_request_lang("en")
    assert lang.tr("error.prompt_empty") == "Prompt must not be empty"
    assert lang.tr("error.unknown_whitebox", method="mtp") == "Unknown white-box method: mtp"
    assert lang.tr("no.such.key") == "no.such.key"            # 两边都没有：返回键名
    missing_in_english = set(json.loads((WEB_DEMO / "messages/zh.json").read_text(encoding="utf-8")))
    missing_in_english -= set(json.loads((WEB_DEMO / "messages/en.json").read_text(encoding="utf-8")))
    for key in missing_in_english:
        assert lang.tr(key)                                   # 英文缺键回退中文而不是键名


def test_message_tables_have_identical_keys() -> None:
    zh = json.loads((WEB_DEMO / "messages/zh.json").read_text(encoding="utf-8"))
    en = json.loads((WEB_DEMO / "messages/en.json").read_text(encoding="utf-8"))
    assert set(zh) == set(en)


@pytest.mark.parametrize(
    ("language", "must_mention", "must_not_mention"),
    [
        ("zh", ["三步", "不改写回答"], ["四步："]),
        ("en", ["three-step", "never rewrites"], ["four steps"]),
    ],
)
def test_cove_detector_principle_matches_the_detector(language, must_mention, must_not_mention) -> None:
    """CoVe 检测器的「方法原理」与后端一致：对已有回答分三步自检、不改写回答；
    四步（含生成修订回答）是缓解侧的 CoVe，不能写进检测器。"""
    source = (WEB_DEMO / "static" / "lang" / f"{language}.js").read_text(encoding="utf-8")
    match = re.search(r'"preset\.principle\.cove_detector":\s*"((?:[^"\\]|\\.)+)"', source)
    assert match, language
    for word in must_mention:
        assert word in match.group(1), word
    for word in must_not_mention:
        assert word not in match.group(1), word


# -- 校验项：稳定 id + 按语言返回的名称（§6 I5） ------------------------------------
def test_validate_checks_carry_stable_ids() -> None:
    report = server.validate_entry({"source": "hf", "repo": "just-a-name"})
    assert [check["id"] for check in report["checks"]] == ["repo_format"]
    ids = {check["id"] for check in server.validate_entry({"source": "local_path", "path": "/nope"})["checks"]}
    assert ids == {"dir_exists", "config_json", "tokenizer_config"}
    lang.use_request_lang("en")
    assert server.validate_entry({"source": "hf", "repo": "org/model"})["checks"][0]["name"] == "Repo ID format (org/model)"


# -- 真实 HTTP 请求：查询参数不影响路由，lang=en 返回英文 ---------------------------
@pytest.fixture(scope="module")
def http_server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.DemoHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def _call(base: str, path: str, *, headers=None, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(base + path, data=data, headers=headers or {})
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, response.read().decode("utf-8")


def test_health_reports_languages_and_query_keeps_routing(http_server) -> None:
    status, text = _call(http_server, "/api/health?lang=en")
    assert status == 200                                      # 带查询串仍命中 /api/health
    body = json.loads(text)
    assert body["languages"] == ["zh", "en"]
    assert body["default_lang"] == "zh"                       # 未设置 TRUSTLLM_LANG：部署默认中文


def test_models_resolve_reports_local_snapshot(http_server, models_root, make_snapshot) -> None:
    """api/models/resolve：仓库 ID → models/ 下是否已有完整快照（只查目录、不下载）。"""
    status, text = _call(http_server, "/api/models/resolve?repo=org/model&lang=en")
    assert status == 200                                      # 带查询串仍命中 /api/models/resolve
    assert json.loads(text) == {
        "repo": "org/model", "local": False, "target": str((models_root / "org" / "model").resolve()),
    }

    snapshot = make_snapshot("org/model")
    status, text = _call(http_server, "/api/models/resolve?repo=org/model")
    assert json.loads(text) == {"repo": "org/model", "local": True, "path": str(snapshot.resolve())}

    status, text = _call(http_server, "/api/models/resolve?repo=bad")
    assert json.loads(text) == {"repo": "bad", "local": False}  # 不合法的 ID 没有下载目标


def test_english_responses_contain_no_chinese(http_server) -> None:
    """服务端产出的文案在 lang=en 下不得含中文（ENGLISH_VERSION.md §7）。"""
    checks = [
        ("/api/env-card", None),
        ("/api/real/validate", {"entry": {"source": "local_path", "path": "/nope"}}),
        ("/api/real/validate", {"entry": {"source": "api", "api": {}}}),
        ("/api/catalog", None),
        ("/api/method", {"method": "mtp", "scenario": "hallucinated"}),
        ("/api/method", {"method": "cove_detector", "scenario": "hallucinated"}),
        ("/api/method", {"method": "dola", "scenario": "hallucinated"}),
        ("/api/method", {"method": "cad", "scenario": "conflict"}),
        ("/api/method", {"method": "cove", "scenario": "hallucinated"}),
    ]
    for path, payload in checks:
        _status, text = _call(http_server, path, headers=HEADERS, payload=payload)
        assert not HAN.search(text), f"{path} 在 lang=en 下返回了中文：{text[:200]}"
    _status, text = _call(http_server, "/api/real/validate?lang=en",
                          payload={"entry": {"source": "local_path", "path": "models/relative"}})
    assert json.loads(text)["checks"][0]["id"] == "absolute_path"
    assert "Absolute path" in text                           # 查询参数同样生效
    # 请求体的 lang 字段也能指定语言（不带请求头）；缺省仍是中文
    _status, text = _call(http_server, "/api/method", payload={"method": "mtp", "scenario": "faithful", "lang": "en"})
    assert json.loads(text)["compare"]["cards"][0]["verdict"] == "Signals are stable"
    _status, text = _call(http_server, "/api/method", payload={"method": "mtp", "scenario": "faithful"})
    assert json.loads(text)["compare"]["cards"][0]["verdict"] == "当前信号较稳定"


def test_page_and_content_are_served(http_server) -> None:
    """页面、运行库、词典与内容包都能从静态目录取到（含嵌套目录和带查询串的地址）。"""
    for path in ("/", "/?lang=en", "/lang.js", "/lang/zh.js", "/lang/en.js", "/lang/shared.js",
                 "/content/zh/index.json", "/content/en/demo.json?lang=en", "/content/en/live_prompts.json"):
        status, text = _call(http_server, path)
        assert status == 200, path
        assert text
    _status, page = _call(http_server, "/")
    assert "lang.js" in page and "lang/en.js" in page
    # 页面标记里没有硬编码中文：文案都由词典渲染（脚本块内的注释另由仓库级检查覆盖）
    markup = re.sub(r"<script>.*?</script>|<!--.*?-->", "", page, flags=re.S)
    assert not HAN.search(markup)
    _status, prompts = _call(http_server, "/content/en/live_prompts.json")
    assert json.loads(prompts)[0] == "What do blue whales eat?"


def test_unknown_language_falls_back_to_chinese(http_server) -> None:
    _status, text = _call(http_server, "/api/env-card?lang=klingon", headers={"X-TrustLLM-Lang": "xx"})
    assert "主模型" in text


def test_english_error_messages(http_server) -> None:
    with pytest.raises(urllib.error.HTTPError) as error:
        _call(http_server, "/api/real/generate", headers=HEADERS, payload={"prompt": "   "})
    assert error.value.code == 400
    assert json.loads(error.value.read().decode("utf-8"))["error"].endswith("Prompt must not be empty")


def test_language_defaults_to_chinese_without_header(http_server) -> None:
    _status, text = _call(http_server, "/api/env-card")
    assert "主模型" in text                                    # 老页面不带语言：仍是中文
    _status, text = _call(http_server, "/api/env-card", headers=HEADERS)
    assert "Main model" in text
