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

import lang
import server  # noqa: E402


# -- /api/env-card：角色定义与 chapter.yaml 同步 --------------------------------
def _manifest_models(name: str) -> dict[str, dict]:
    """chapter.yaml（中文基准）或 chapter.en.yaml（英文覆盖层）的 models 段，按 role 索引。"""
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
    return {role["role"]: role for role in data.get("models") or []}


def test_env_card_roles_mirror_chapter_yaml() -> None:
    by_role = _manifest_models("chapter.yaml")
    roles = server.env_card_roles()
    assert {role["role"] for role in roles} == set(by_role)
    for card_role in roles:
        spec = by_role[card_role["role"]]
        assert card_role["title"] == spec["title"]
        assert card_role["required"] == bool(spec.get("required", True))
        # 卡片只显示实时后端支持的来源：accepts 是清单 accepts 的子集
        assert set(card_role["accepts"]) <= set(spec.get("accepts") or [])
        assert card_role["default"] == spec.get("default")


def test_env_card_english_titles_mirror_overlay() -> None:
    # 英文标题与清单英文覆盖层 chapter.en.yaml 保持同步（ENGLISH_VERSION.md §2.3）
    overlay = _manifest_models("chapter.en.yaml")
    lang.use_request_lang("en")
    for card_role in server.env_card_roles():
        assert card_role["title"] == overlay[card_role["role"]]["title"]
        assert card_role["title"] != _manifest_models("chapter.yaml")[card_role["role"]]["title"]


def test_env_card_roles_exclude_api_source() -> None:
    # 实时工作台不可加载 API 模型（仅批量链路支持），卡片不得出现 api 来源
    for role in server.env_card_roles():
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


# -- hf 仓库的本地副本（repo-root MODEL_SNAPSHOT.md）：校验只查目录、不下载 ------------------
def test_validate_hf_reports_local_snapshot_as_info_item(models_root, make_snapshot) -> None:
    # 尚未下载：信息项仍为通过，并指出首次运行会下载到哪
    info = server.validate_entry({"source": "hf", "repo": "org/model"})["checks"][-1]
    assert info["id"] == "local_snapshot" and info["ok"] is True
    assert "未下载" in info["detail"] and str((models_root / "org" / "model").resolve()) in info["detail"]

    snapshot = make_snapshot("org/model")
    info = server.validate_entry({"source": "hf", "repo": "org/model"})["checks"][-1]
    assert info["ok"] is True and str(snapshot.resolve()) in info["detail"] and "未下载" not in info["detail"]


def test_validate_hf_without_valid_repo_has_no_snapshot_item(models_root) -> None:
    report = server.validate_entry({"source": "hf", "repo": "just-a-name"})
    assert [check["id"] for check in report["checks"]] == ["repo_format"]
    assert report["ok"] is False


def test_validate_hf_snapshot_item_follows_request_language(make_snapshot) -> None:
    make_snapshot("org/model")
    lang.use_request_lang("en")
    info = server.validate_entry({"source": "hf", "repo": "org/model"})["checks"][-1]
    assert info["name"] == "Local snapshot" and "Already downloaded" in info["detail"]
