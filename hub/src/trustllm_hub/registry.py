"""Chapter registry: discover toolkits via their ``chapter.yaml`` manifests.

A chapter toolkit joins the hub by dropping a folder with a ``chapter.yaml``
into the repository — no hub code changes. The manifest declares how the hub
launches the chapter's own frontend server, how the hub executes a run from a
unified YAML, which model roles the chapter consumes and which parameters the
hub UI should render.

``chapter.yaml`` is the Chinese base manifest. A sibling
``chapter.<lang>.yaml`` (see ``OVERLAY_LANGUAGES``) overlays the translatable
fields for another language; ``public_view(language)`` returns the view in the
requested language (repo-root ENGLISH_VERSION.md §2.3).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

_TOOLKIT_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_PARAM_TYPES = {"enum", "int", "float", "bool", "text"}
_PLACEHOLDER_PATTERN = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_.]*)\}")
_COMMAND_PLACEHOLDERS = {"conda", "python", "yaml", "output_dir", "port", "config"}

BASE_LANGUAGE = "zh"
LANGUAGES = ("zh", "en")
# ``chapter.<lang>.yaml`` overlays exist for these languages; the base language needs none.
OVERLAY_LANGUAGES = ("en",)
_OVERLAY_KEYS = {"lang", "title", "brief", "models", "params"}
_OVERLAY_ENTRY_KEYS = {"role", "key", "title", "default", "option_labels"}


def normalize_language(value: Any) -> str:
    """A known language as-is; anything else is the base language."""
    return value if isinstance(value, str) and value in LANGUAGES else BASE_LANGUAGE


class ManifestError(ValueError):
    """Raised when a chapter.yaml is missing required structure."""


class ChapterManifest:
    def __init__(
        self,
        data: dict[str, Any],
        directory: Path,
        overlays: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.data = data
        self.directory = directory
        # language → overlay content (``chapter.<lang>.yaml``), translatable fields only
        self.overlays: dict[str, dict[str, Any]] = overlays or {}

    # -- identity ---------------------------------------------------------
    @property
    def toolkit(self) -> str:
        return str(self.data["toolkit"])

    @property
    def name(self) -> str:
        """Display name shown in the hub sidebar; the ``toolkit`` id when unset.

        ``toolkit`` is an internal key (chapter URLs, API paths, language and
        storage keys) and must stay stable; ``name`` is only how a chapter is
        labelled, so a toolkit can carry a product name (e.g. ``unmirage``).
        """
        return str(self.data.get("name") or "").strip() or self.toolkit

    @property
    def chapter(self) -> int | str:
        return self.data["chapter"]

    @property
    def title(self) -> str:
        return str(self.data.get("title") or self.toolkit)

    @property
    def brief(self) -> str:
        return str(self.data.get("brief") or "")

    @property
    def enabled(self) -> bool:
        return bool(self.data.get("enabled", True))

    @property
    def version(self) -> str:
        """Chapter's own release version, independent of the hub's."""
        return str(self.data.get("version") or "")

    # -- frontend ----------------------------------------------------------
    @property
    def frontend(self) -> dict[str, Any]:
        return self.data.get("frontend") or {}

    @property
    def frontend_mode(self) -> str:
        # "iframe" is the legacy alias of "proxy" (same-origin reverse proxy).
        raw = str(self.frontend.get("mode") or "proxy")
        return "proxy" if raw in {"proxy", "iframe"} else raw

    @property
    def frontend_autostart(self) -> bool:
        return bool(self.frontend.get("autostart", False))

    @property
    def frontend_server(self) -> dict[str, Any] | None:
        return self.frontend.get("server") or None

    @property
    def frontend_entry(self) -> str:
        return str(self.frontend.get("entry") or "/")

    @property
    def frontend_proxy_path(self) -> str:
        entry = self.frontend_entry
        return f"/proxy/{self.toolkit}/{entry.lstrip('/')}" if entry != "/" else f"/proxy/{self.toolkit}/"

    def frontend_port(self, default: int) -> int:
        server = self.frontend_server or {}
        return int(server.get("port", default))

    def frontend_url(self, port: int) -> str:
        if self.frontend_mode == "proxy":
            return self.frontend_proxy_path
        return f"http://127.0.0.1:{port}{self.frontend_entry}"

    # -- env setup -----------------------------------------------------------
    @property
    def setup(self) -> dict[str, Any] | None:
        """Optional env-provisioning declaration (``setup`` in chapter.yaml).

        ```yaml
        setup:
          conda_env: hallullm   # hub 启动前检查该 conda 环境是否存在
          script: setup.sh           # 缺失时 bash 执行（相对章节目录）
          timeout: 7200              # 可选，安装超时秒数
        ```
        """
        return self.data.get("setup") or None

    @property
    def setup_env(self) -> str | None:
        setup = self.setup
        return str(setup["conda_env"]) if setup else None

    @property
    def setup_script(self) -> Path | None:
        setup = self.setup
        return (self.directory / str(setup["script"])).resolve() if setup else None

    @property
    def setup_timeout(self) -> int | None:
        setup = self.setup
        return int(setup["timeout"]) if setup and setup.get("timeout") else None

    # -- backend -----------------------------------------------------------
    @property
    def backend(self) -> dict[str, Any]:
        return self.data.get("backend") or {}

    @property
    def backend_command(self) -> list[str]:
        return [str(part) for part in self.backend.get("command") or []]

    @property
    def backend_timeout(self) -> int:
        return int(self.backend.get("timeout") or 3600)

    @property
    def backend_cwd(self) -> Path:
        return (self.directory / str(self.backend.get("cwd") or ".")).resolve()

    # -- models ------------------------------------------------------------
    @property
    def models(self) -> list[dict[str, Any]]:
        return list(self.data.get("models") or [])

    def model_role(self, role: str) -> dict[str, Any] | None:
        for spec in self.models:
            if spec.get("role") == role:
                return spec
        return None

    # -- params / results ---------------------------------------------------
    @property
    def params(self) -> list[dict[str, Any]]:
        return list(self.data.get("params") or [])

    @property
    def results(self) -> dict[str, Any]:
        return self.data.get("results") or {}

    # -- placeholder expansion ------------------------------------------------
    def fill_command(
        self,
        command: list[str],
        *,
        conda_bin: str,
        python_bin: str,
        yaml_path: str | None = None,
        output_dir: str | None = None,
        port: int | None = None,
        config_path: str | None = None,
    ) -> list[str]:
        values: dict[str, str] = {
            "conda": conda_bin,
            "python": python_bin,
            "port": str(port if port is not None else ""),
            "yaml": yaml_path or "",
            "output_dir": output_dir or "",
            "config": config_path or "",
        }
        filled = []
        for part in command:
            def _sub(match: re.Match[str]) -> str:
                key = match.group(1)
                value = values.get(key)
                if value is None or (value == "" and key not in ("conda", "python")):
                    raise ManifestError(f"命令占位符 {{{key}}} 缺少对应值")
                return value
            filled.append(_PLACEHOLDER_PATTERN.sub(_sub, part))
        return filled

    def render_config_template(
        self,
        template: dict[str, Any],
        *,
        port: int,
        port_key: str | None,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        """Render the frontend server's config template (nested mapping).

        Placeholders resolve against ``params`` with dotted paths such as
        ``models.guard.entry`` or ``common.device``; ``{port}`` is always
        available and is also injected at ``port_key`` when given.
        """

        def resolve(value: Any) -> Any:
            if isinstance(value, dict):
                return {key: resolve(item) for key, item in value.items()}
            if isinstance(value, list):
                return [resolve(item) for item in value]
            if isinstance(value, str):
                def _sub(match: re.Match[str]) -> str:
                    key = match.group(1)
                    if key == "port":
                        return str(port)
                    # 空字符串是合法值（可选角色未填时由 chapter_server 显式填 ""）；
                    # 缺 key 或 None 仍然报错，避免静默渲染空模型。
                    if key not in params or params[key] is None:
                        raise ManifestError(f"前端服务配置占符 {{{key}}} 缺少对应值")
                    return str(params[key])
                return _PLACEHOLDER_PATTERN.sub(_sub, value)
            return value

        rendered = resolve(template)
        if port_key:
            node: dict[str, Any] = rendered
            keys = port_key.split(".")
            for key in keys[:-1]:
                child = node.setdefault(key, {})
                if not isinstance(child, dict):
                    raise ManifestError(f"config_port_key 的路径 {port_key} 不是映射")
                node = child
            node[keys[-1]] = port
        return rendered

    def public_view(
        self,
        port: int | None = None,
        server_state: str = "unsupported",
        language: str = BASE_LANGUAGE,
    ) -> dict[str, Any]:
        """Manifest as the hub frontend sees it; text fields follow ``language``.

        The base manifest is Chinese. A ``chapter.<lang>.yaml`` overlay replaces
        the translatable fields (title, brief, model-role and parameter titles,
        text / enum defaults, option labels). A language without an overlay, or
        the base language, gets the base view.
        """
        frontend: dict[str, Any] = {"mode": self.frontend_mode, "autostart": self.frontend_autostart}
        if self.frontend_server:
            frontend["port"] = port
            frontend["url"] = self.frontend_url(port) if (port or self.frontend_mode == "proxy") else None
            frontend["state"] = server_state
        view = {
            "chapter": self.chapter,
            "title": self.title,
            "toolkit": self.toolkit,
            "name": self.name,
            "enabled": self.enabled,
            "brief": self.brief,
            "version": self.version,
            "models": self.models,
            "params": self.params,
            "results": self.results,
            "frontend": frontend,
            "backend_timeout": self.backend_timeout,
            # languages the manifest itself provides text for (base + overlays)
            "languages": [BASE_LANGUAGE, *self.overlays],
        }
        overlay = self.overlays.get(language)
        return _apply_overlay(view, overlay) if overlay else view

    def supports_language(self, language: str) -> bool:
        """Whether the manifest has an overlay for this language."""
        return language in self.overlays


def _validate_param(spec: Any, index: int) -> dict[str, Any]:
    where = f"params[{index}]"
    if not isinstance(spec, dict) or not spec.get("key"):
        raise ManifestError(f"{where} 必须是含 key 的映射")
    ptype = spec.get("type") or "text"
    if ptype not in _PARAM_TYPES:
        raise ManifestError(f"{where}.type 必须是 {sorted(_PARAM_TYPES)} 之一")
    if ptype == "enum" and not spec.get("options"):
        raise ManifestError(f"{where} type=enum 需要 options 列表")
    return spec


def _validate_param_overlay(spec: dict[str, Any], entry: dict[str, Any], where: str) -> None:
    """An overlay ``default`` may only replace a text / enum default and must fit the type."""
    if "default" not in entry and "option_labels" not in entry:
        return
    ptype = spec.get("type") or "text"
    if "default" in entry:
        if ptype not in {"text", "enum"}:
            raise ManifestError(
                f"{where}.default 只能覆盖 text / enum 类型参数的默认值（{spec.get('key')} 是 {ptype}）"
            )
        value = entry["default"]
        if ptype == "text" and not isinstance(value, str):
            raise ManifestError(f"{where}.default 必须是字符串")
        if ptype == "enum" and value not in (spec.get("options") or []):
            raise ManifestError(f"{where}.default 必须是 options 之一: {spec.get('options')}")
    if "option_labels" in entry:
        labels = entry["option_labels"]
        if ptype != "enum" or not isinstance(labels, dict):
            raise ManifestError(f"{where}.option_labels 只适用于 enum 参数，且必须是映射")
        unknown = set(labels) - set(spec.get("options") or [])
        if unknown:
            raise ManifestError(f"{where}.option_labels 含非选项值: {sorted(unknown)}")


def _validate_overlay(path: Path, language: str, data: dict[str, Any]) -> dict[str, Any]:
    """Load ``chapter.<lang>.yaml`` and check it against the base manifest.

    Only translatable fields are allowed, and every list entry must match a
    ``role`` / ``key`` of the base manifest, so a renamed parameter fails at hub
    startup instead of being silently dropped.
    """
    overlay = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(overlay, dict):
        raise ManifestError(f"{path} 必须是 YAML 映射")
    unknown = set(overlay) - _OVERLAY_KEYS
    if unknown:
        raise ManifestError(f"{path} 含未知字段: {sorted(unknown)}")
    if overlay.get("lang", language) != language:
        raise ManifestError(f"{path} 的 lang 必须是 {language}")
    for section, match_key in (("models", "role"), ("params", "key")):
        base = {str(spec.get(match_key)): spec for spec in data.get(section) or []}
        entries = overlay.get(section) or []
        if not isinstance(entries, list):
            raise ManifestError(f"{path}.{section} 必须是数组")
        for index, entry in enumerate(entries):
            where = f"{path} {section}[{index}]"
            if not isinstance(entry, dict):
                raise ManifestError(f"{where} 必须是映射")
            unknown = set(entry) - _OVERLAY_ENTRY_KEYS
            if unknown:
                raise ManifestError(f"{where} 含未知字段: {sorted(unknown)}")
            if str(entry.get(match_key)) not in base:
                raise ManifestError(
                    f"{where} 的 {match_key} 在 chapter.yaml 里找不到: {entry.get(match_key)}"
                )
            if section == "params":
                _validate_param_overlay(base[str(entry[match_key])], entry, where)
    return overlay


def _apply_overlay(view: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Copy of a manifest view with the overlay's translatable fields applied."""
    localized = {
        **view,
        "title": overlay["title"] if "title" in overlay else view["title"],
        "brief": overlay["brief"] if "brief" in overlay else view["brief"],
    }
    for section, match_key in (("models", "role"), ("params", "key")):
        patches = {entry[match_key]: entry for entry in overlay.get(section) or []}
        localized[section] = [
            {**spec, **{key: value for key, value in patches[spec[match_key]].items() if key != match_key}}
            if spec.get(match_key) in patches else dict(spec)
            for spec in view[section]
        ]
    return localized


def load_manifest(path: Path) -> ChapterManifest:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ManifestError(f"{path} 必须是 YAML 映射")
    directory = path.resolve().parent

    for key in ("chapter", "title", "toolkit", "backend", "models"):
        if key not in data:
            raise ManifestError(f"{path} 缺少必填字段: {key}")
    if not isinstance(data["chapter"], (int, str)) or isinstance(data["chapter"], bool):
        raise ManifestError(f"{path}.chapter 必须是章号（整数）或范围（字符串）")
    if not _TOOLKIT_PATTERN.match(str(data["toolkit"])):
        raise ManifestError(f"{path}.toolkit 只能包含小写字母、数字、'-' 和 '_'")
    if not isinstance(data["title"], str) or not data["title"].strip():
        raise ManifestError(f"{path}.title 必须是非空字符串")

    backend = data["backend"]
    if not isinstance(backend, dict) or not backend.get("command"):
        raise ManifestError(f"{path}.backend.command 必须是非空字符串数组")
    for part in backend["command"]:
        if not isinstance(part, str) or not part:
            raise ManifestError(f"{path}.backend.command 必须是非空字符串数组")
        for key in _PLACEHOLDER_PATTERN.findall(part):
            if key not in _COMMAND_PLACEHOLDERS:
                raise ManifestError(f"{path}.backend.command 含未知占位符 {{{key}}}")

    frontend = data.get("frontend") or {}
    if not isinstance(frontend, dict):
        raise ManifestError(f"{path}.frontend 必须是映射")
    if str(frontend.get("mode") or "proxy") not in {"proxy", "iframe", "iframe-direct", "link"}:
        raise ManifestError(f"{path}.frontend.mode 必须是 'proxy'、'iframe-direct' 或 'link'")
    server = frontend.get("server")
    if server is not None:
        if not isinstance(server, dict) or not server.get("command"):
            raise ManifestError(f"{path}.frontend.server.command 必须是非空字符串数组")
        if not isinstance(server.get("port"), int):
            raise ManifestError(f"{path}.frontend.server.port 必须是整数")
        for part in server["command"]:
            for key in _PLACEHOLDER_PATTERN.findall(str(part)):
                if key not in _COMMAND_PLACEHOLDERS:
                    raise ManifestError(f"{path}.frontend.server.command 含未知占位符 {{{key}}}")
        if server.get("config") is not None:
            if not isinstance(server["config"], dict):
                raise ManifestError(f"{path}.frontend.server.config 必须是映射")
            if server.get("config_port_key") is not None and not isinstance(server["config_port_key"], str):
                raise ManifestError(f"{path}.frontend.server.config_port_key 必须是字符串")
        if server.get("env") is not None and not isinstance(server["env"], dict):
            raise ManifestError(f"{path}.frontend.server.env 必须是映射")

    setup = data.get("setup")
    if setup is not None:
        if not isinstance(setup, dict):
            raise ManifestError(f"{path}.setup 必须是映射")
        for key in ("conda_env", "script"):
            if not str(setup.get(key) or "").strip():
                raise ManifestError(f"{path}.setup 缺少必填字段: {key}")
        if "/" in str(setup["conda_env"]) or " " in str(setup["conda_env"]):
            raise ManifestError(f"{path}.setup.conda_env 不能包含空格或路径分隔符")
        script = str(setup["script"])
        if Path(script).is_absolute() or ".." in Path(script).parts:
            raise ManifestError(f"{path}.setup.script 必须是章节目录内的相对路径")
        if setup.get("timeout") is not None and (not isinstance(setup["timeout"], int) or setup["timeout"] <= 0):
            raise ManifestError(f"{path}.setup.timeout 必须是正整数（秒）")

    models = data["models"]
    if not isinstance(models, list) or not models:
        raise ManifestError(f"{path}.models 必须是非空数组")
    roles: set[str] = set()
    for index, spec in enumerate(models):
        where = f"models[{index}]"
        if not isinstance(spec, dict) or not spec.get("role"):
            raise ManifestError(f"{where} 必须是含 role 的映射")
        if spec["role"] in roles:
            raise ManifestError(f"{where}.role 重复: {spec['role']}")
        roles.add(spec["role"])
        accepts = spec.get("accepts") or ["local_path", "hf"]
        if not isinstance(accepts, list) or not accepts:
            raise ManifestError(f"{where}.accepts 必须是非空数组")

    for index, spec in enumerate(data.get("params") or []):
        _validate_param(spec, index)

    results = data.get("results") or {}
    if not isinstance(results, dict):
        raise ManifestError(f"{path}.results 必须是映射")

    # Sibling chapter.<lang>.yaml files are the other languages' overlays.
    overlays: dict[str, dict[str, Any]] = {}
    for language in OVERLAY_LANGUAGES:
        overlay_path = path.with_name(f"chapter.{language}.yaml")
        if overlay_path.is_file():
            overlays[language] = _validate_overlay(overlay_path, language, data)
    return ChapterManifest(data=data, directory=directory, overlays=overlays)


class Registry:
    """All chapter manifests found under the configured scan roots."""

    def __init__(self, manifests: list[ChapterManifest]) -> None:
        self._by_toolkit: dict[str, ChapterManifest] = {}
        for manifest in manifests:
            self._by_toolkit[manifest.toolkit] = manifest

    def get(self, toolkit: str) -> ChapterManifest:
        if toolkit not in self._by_toolkit:
            raise KeyError(f"未注册的章节工具包: {toolkit}")
        return self._by_toolkit[toolkit]

    def has(self, toolkit: str) -> bool:
        return toolkit in self._by_toolkit

    def replace(self, manifest: ChapterManifest) -> None:
        """Use the freshly cloned chapter manifest after installation."""
        self._by_toolkit[manifest.toolkit] = manifest

    def all(self) -> list[ChapterManifest]:
        return sorted(self._by_toolkit.values(), key=lambda item: str(item.chapter))


def scan_registry(chapter_dirs: list[Path]) -> Registry:
    manifests: list[ChapterManifest] = []
    seen: set[str] = set()
    for directory in chapter_dirs:
        manifest_path = directory / "chapter.yaml"
        if not manifest_path.is_file():
            continue
        manifest = load_manifest(manifest_path)
        if manifest.toolkit in seen:
            raise ManifestError(f"toolkit 重复注册: {manifest.toolkit}（{directory}）")
        seen.add(manifest.toolkit)
        manifests.append(manifest)
    return Registry(manifests)


__all__ = [
    "BASE_LANGUAGE",
    "ChapterManifest",
    "LANGUAGES",
    "ManifestError",
    "OVERLAY_LANGUAGES",
    "Registry",
    "load_manifest",
    "normalize_language",
    "scan_registry",
]
