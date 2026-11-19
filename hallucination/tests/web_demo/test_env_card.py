"""「模型与运行环境」内置卡片的服务端支撑（ENV_CARD.md）。

覆盖：/api/env-card 的角色定义与 chapter.yaml models: 段的同步关系，
以及 api/real/validate 轻量校验（本地路径/config.json/tokenizer、HF 仓库 ID、API 字段）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("numpy")  # server.py 顶层导入 real_backend（依赖 numpy）

WEB_DEMO = Path(__file__).resolve().parents[2] / "web_demo"
ROOT = WEB_DEMO.parent
if str(WEB_DEMO) not in sys.path:
    sys.path.insert(0, str(WEB_DEMO))

import server  # noqa: E402


# -- /api/env-card：角色定义与 chapter.yaml 同步 --------------------------------
def _chapter_yaml_models() -> list[dict] | None:
    yaml = pytest.importorskip("yaml")
    manifest = yaml.safe_load((ROOT / "chapter.yaml").read_text(encoding="utf-8"))
    return manifest.get("models") or []


def test_env_card_roles_mirror_chapter_yaml() -> None:
    models = _chapter_yaml_models()
    by_role = {role["role"]: role for role in models}
    assert {role["role"] for role in server.ENV_CARD_ROLES} == set(by_role)
    for card_role in server.ENV_CARD_ROLES:
        spec = by_role[card_role["role"]]
        assert card_role["title"] == spec["title"]
        assert card_role["required"] == bool(spec.get("required", True))
        # 卡片只显示实时后端支持的来源：accepts 是清单 accepts 的子集
        assert set(card_role["accepts"]) <= set(spec.get("accepts") or [])
        assert card_role["default"] == spec.get("default")


def test_env_card_roles_exclude_api_source() -> None:
    # 实时工作台不可加载 API 模型（仅批量链路支持），卡片不得出现 api 来源
    for role in server.ENV_CARD_ROLES:
        assert "api" not in role["accepts"]


# -- api/real/validate：轻量校验（不加载权重） ----------------------------------
def test_validate_local_path_missing_dir(tmp_path) -> None:
    report = server.validate_entry({"source": "local_path", "path": str(tmp_path / "nope")})
    assert report["ok"] is False
    names = {check["name"] for check in report["checks"]}
    assert "目录存在" in names


def test_validate_local_path_relative_rejected() -> None:
    report = server.validate_entry({"source": "local_path", "path": "models/relative"})
    assert report["ok"] is False


def test_validate_local_path_complete(tmp_path) -> None:
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    (tmp_path / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    report = server.validate_entry({"source": "local_path", "path": str(tmp_path)})
    assert report["ok"] is True


def test_validate_hf_repo_format() -> None:
    assert server.validate_entry({"source": "hf", "repo": "org/model"})["ok"] is True
    assert server.validate_entry({"source": "hf", "repo": "just-a-name"})["ok"] is False
    assert server.validate_entry({"source": "hf", "repo": ""})["ok"] is False


def test_validate_api_fields() -> None:
    full = {"source": "api", "api": {"base_url": "https://x/v1", "api_key_env": "K", "model": "m"}}
    assert server.validate_entry(full)["ok"] is True
    assert server.validate_entry({"source": "api", "api": {"base_url": "", "api_key_env": "K", "model": "m"}})["ok"] is False


def test_validate_via_handle_real() -> None:
    body = server.handle_real("validate", {"entry": {"source": "hf", "repo": "org/model"}})
    assert body["ok"] is True
    assert all(check["ok"] for check in body["checks"])


# -- api/real/config：卡片自动同步（无应用按钮，免探针轻同步） ------------------
def test_config_action_syncs_pending(monkeypatch) -> None:
    monkeypatch.setattr(server.REAL, "_pending_model", "")
    monkeypatch.setattr(server.REAL, "_pending_device", None)
    monkeypatch.setattr(server.REAL, "_pending_dtype", "auto")
    body = server.handle_real("config", {"model": "/data3/models/X", "device": "cuda:1", "dtype": "bfloat16"})
    assert body["model"] == "/data3/models/X"
    assert body["device"] == "cuda:1"
    assert body["dtype"] == "bfloat16"
    # dtype 传 auto 显式复位；空 model 不覆盖既有待用模型
    body = server.handle_real("config", {"model": "", "device": "", "dtype": "auto"})
    assert body["dtype"] == "auto"
    assert body["model"] == "/data3/models/X"
