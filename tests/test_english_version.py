"""仓库级检查：各组件英文版规范（仓库根 ENGLISH_VERSION.md §7）的自动化检查。

每个组件完成英文版改造后在 ``COMPONENTS`` 里登记；未登记的组件不参与检查。
组件自己的专项测试（接口在 lang=en 下的响应等）放各自测试目录。

检查项：
- 词典键对齐：zh.js 与 en.js、shared.js 的两份词典键集合相同；
- 用到的键都存在：代码与页面里出现的词典键（含 data-text 属性、TABS 等数据里登记的键）都在词典里；
- 逻辑文件无硬编码中文：逻辑文件的字符串、HTML 文本与属性里不许有中文（注释不算），
  同时禁止业务逻辑里出现语言判断（如 ``lang === "en"``）；
- 内容包同构：zh/ 与 en/ 文件同名，某种语言确实没有的文件在其 index.json 的 missing 里声明；
- 共享件一致：lang.js、env-card.js、lang/shared.js、update.js 在各已登记组件里的拷贝与基准完全相同
  （update.js 允许文件头的「本章差异点」不同）。

不在范围内的文字不检查：代码注释、文档字符串、控制台日志（``print(...)`` 的参数）、命令行帮助
（argparse 的 ``help=``）。
"""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CJK = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")
# 只含中文标点（如全角括号）不算硬编码文案：必须有汉字才算
HAN = re.compile(r"[\u4e00-\u9fff]")
# 语言自称等必须原样显示的字面量：文件 -> 允许的汉字字面量
ALLOWED_LITERALS: dict[str, tuple[str, ...]] = {
    "hallucination/web_demo/static/lang.js": ("\"中文\"",),
}
LANG_BRANCH = re.compile(r"\blang(?:uage)?\s*(?:===|==|!==|!=)\s*[\"'](zh|en)[\"']")
# 各章拷贝使用的共享件；第一个登记的组件是基准
SHARED_FILES = ("lang.js", "env-card.js", "lang/shared.js", "update.js")


@dataclass(frozen=True)
class Component:
    """一个已登记组件的检查范围（路径相对仓库根）。"""

    static: str                     # 前端静态目录（含 lang.js、lang/、content/）
    logic: tuple[str, ...]          # 参与检查的逻辑文件（.js / .html / .py）
    methods: tuple[str, ...]        # 方法 id：动态键 method.{id} 必须都有文案
    checks: tuple[str, ...]         # 校验项 id：动态键 envcard.check.{id} 必须都有文案


COMPONENTS: dict[str, Component] = {
    "hallucination": Component(
        static="hallucination/web_demo/static",
        logic=(
            "hallucination/web_demo/static/lang.js",
            "hallucination/web_demo/static/index.html",
            "hallucination/web_demo/static/mode.js",
            "hallucination/web_demo/static/real.js",
            "hallucination/web_demo/static/preset.js",
            "hallucination/web_demo/static/env-card.js",
            "hallucination/web_demo/static/update.js",
            "hallucination/web_demo/server.py",
            "hallucination/web_demo/lang.py",
            "hallucination/web_demo/content.py",
            "hallucination/web_demo/catalog.py",
            "hallucination/web_demo/presets_detection.py",
            "hallucination/web_demo/presets_mitigation.py",
            "hallucination/web_demo/real_backend.py",
            "hallucination/web_demo/worker.py",
            "hallucination/src/hallucination/hub_adapter.py",
        ),
        methods=(
            "mtp", "lntp", "token_entropy", "eigenscore", "effective_rank",
            "p_true", "exact_match", "exact_match_consistency", "response_cosine",
            "response_cosine_consistency", "semantic_entropy", "response_semantic_entropy",
            "selfcheck_ngram", "selfcheck_nli", "bertscore", "selfcheck_bertscore",
            "factscore", "cove_detector", "dola", "iti", "cad", "cove",
        ),
        checks=(
            "entry_object", "absolute_path", "path_not_empty", "dir_exists", "config_json",
            "tokenizer_config", "repo_format", "local_snapshot", "base_url_present",
            "api_key_env_present", "model_present",
        ),
    ),
}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _dictionary_keys(relative: str, language: str) -> set[str]:
    """词典文件里某种语言的键：``UI_TEXT.<lang> = Object.assign(..., { "key": ... })``。"""
    source = _read(relative)
    match = re.search(r"window\.UI_TEXT\." + language + r"\s*=\s*Object\.assign\([^\n]*\{(.*?)\n\}\);", source, re.S)
    assert match, f"{relative} 里没有 {language} 词典"
    return set(re.findall(r'"((?:[^"\\]|\\.)+)"\s*:', match.group(1)))


def _used_keys(relative: str) -> set[str]:
    """代码与页面里静态可解析的词典键。"""
    source = _read(relative)
    keys = set(re.findall(r"\b(?:t|tf|tr)\(\s*\"((?:[^\"\\]|\\.)+)\"", source))
    keys |= set(re.findall(r"data-text(?!-mode\b)(?:-[a-z-]+)?=\"([^\"]+)\"", source))
    keys |= set(re.findall(r"\b(?:titleKey|labelKey|runKey)\s*:\s*\"([^\"]+)\"", source))
    return {key for key in keys if not key.endswith(".")}


# ---------- 词典 ----------
@pytest.mark.parametrize("name", sorted(COMPONENTS))
def test_dictionary_keys_match(name: str) -> None:
    static = COMPONENTS[name].static
    zh, en = _dictionary_keys(f"{static}/lang/zh.js", "zh"), _dictionary_keys(f"{static}/lang/en.js", "en")
    assert zh == en, f"lang/zh.js 与 lang/en.js 键不一致：只在中文里 {sorted(zh - en)}；只在英文里 {sorted(en - zh)}"
    shared_zh = _dictionary_keys(f"{static}/lang/shared.js", "zh")
    shared_en = _dictionary_keys(f"{static}/lang/shared.js", "en")
    assert shared_zh == shared_en, "lang/shared.js 两份词典键不一致"
    overlap = zh & shared_zh
    assert not overlap, f"组件词典与共享件词典重复定义了键：{sorted(overlap)}"


@pytest.mark.parametrize("name", sorted(COMPONENTS))
def test_used_keys_exist(name: str) -> None:
    spec = COMPONENTS[name]
    known = _dictionary_keys(f"{spec.static}/lang/zh.js", "zh") | _dictionary_keys(f"{spec.static}/lang/shared.js", "zh")
    used: set[str] = set()
    for relative in spec.logic:
        if relative.endswith((".js", ".html")):
            used |= _used_keys(relative)
    # 动态拼出的键：页签、方法、校验项、原子事实判定
    used |= {f"tab.{tab}" for tab in ("whitebox", "blackbox", "mitigation")}
    used |= {f"method.{method}" for method in spec.methods}
    used |= {f"envcard.check.{check}" for check in spec.checks}
    used |= {f"preset.claim.{label}" for label in ("supported", "contradicted", "unknown")}
    missing = sorted(used - known)
    assert not missing, f"代码里用到但词典里没有的键：{missing}"


# ---------- 逻辑文件无硬编码中文 ----------
def _strip_js_comments(source: str) -> str:
    """去掉 JS 注释，保留其余字符（字符串、模板字面量与正则字面量原样保留，换行数不变）。"""
    out: list[str] = []
    i, n = 0, len(source)
    mode = "code"  # code | str | tpl | regex
    quote = ""     # 当前字符串的引号
    stack: list[int] = []  # 模板字面量里 ${ 的花括号深度
    depth = 0
    while i < n:
        char = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if mode == "code":
            if char == "/" and nxt == "/":
                while i < n and source[i] != "\n":
                    i += 1
                continue
            if char == "/" and nxt == "*":
                end = source.find("*/", i + 2)
                stop = n if end < 0 else end + 2
                out.append("\n" * source.count("\n", i, stop))
                i = stop
                continue
            if char in "'\"":
                mode, quote = "str", char
            elif char == "`":
                mode = "tpl"
            elif char == "/":
                # 正则字面量的启发式：前一个非空白字符是运算符/括号/起始，或紧跟 return 等关键字
                before = "".join(out).rstrip()
                if not before or before[-1] in "(,=:[!&|?{;" or before.endswith(("return", "typeof")):
                    mode = "regex"
            elif char == "{":
                depth += 1
            elif char == "}":
                if stack and stack[-1] == depth:
                    stack.pop()
                    mode = "tpl"
                else:
                    depth -= 1
            out.append(char)
            i += 1
        elif mode == "str":
            if char == "\\":
                out.append(source[i : i + 2])
                i += 2
                continue
            if char == quote:
                mode = "code"
            out.append(char)
            i += 1
        elif mode == "tpl":
            if char == "\\":
                out.append(source[i : i + 2])
                i += 2
                continue
            if char == "`":
                mode = "code"
            elif char == "$" and nxt == "{":
                stack.append(depth)
                mode = "code"
                out.append("${")
                i += 2
                continue
            out.append(char)
            i += 1
        else:  # regex
            if char == "\\":
                out.append(source[i : i + 2])
                i += 2
                continue
            if char == "/" or char == "\n":
                mode = "code"
            out.append(char)
            i += 1
    return "".join(out)


class _HtmlText(HTMLParser):
    """收集文本节点与属性值；<script> 内容按 JS 处理。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pieces: list[str] = []
        self._script: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self._script = []
        for _name, value in attrs:
            if value:
                self.pieces.append(value)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._script is not None:
            self.pieces.append(_strip_js_comments("".join(self._script)))
            self._script = None

    def handle_data(self, data: str) -> None:
        if self._script is not None:
            self._script.append(data)
        else:
            self.pieces.append(data)


def _han_outside_comments(relative: str) -> list[tuple[int, str]]:
    """返回 (行号, 片段) 列表：注释之外出现汉字的位置。"""
    source = _read(relative)
    hits: list[tuple[int, str]] = []
    if relative.endswith(".py"):
        tree = ast.parse(source)
        docstrings: set[int] = set()
        # 不算文案的字符串：文档字符串、print(...) 的参数（控制台日志）、argparse 的 help=
        skipped: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                body = getattr(node, "body", None)
                if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                    docstrings.add(id(body[0].value))
            if isinstance(node, ast.Call):
                callee = node.func
                is_print = isinstance(callee, ast.Name) and callee.id == "print"
                is_logging = isinstance(callee, ast.Attribute) and callee.attr in {"debug", "info", "warning", "error"}
                args = list(node.args) if is_print or is_logging else []
                args += [keyword.value for keyword in node.keywords if keyword.arg == "help"]
                for argument in args:
                    skipped.update(id(child) for child in ast.walk(argument))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and id(node) not in skipped
            ):
                if HAN.search(node.value):
                    line = node.lineno
                    hits.append((line, f"{line}: {node.value.strip()[:60]}"))
    elif relative.endswith(".js"):
        kept = _strip_js_comments(source)
        for literal in ALLOWED_LITERALS.get(relative, ()):
            kept = kept.replace(literal, '""')
        offset = 0
        for line in kept.splitlines(keepends=True):
            if HAN.search(line):
                hits.append((offset + 1, f"{offset + 1}: {line.strip()[:80]}"))
            offset += line.count("\n")
    elif relative.endswith(".html"):
        parser = _HtmlText()
        parser.feed(source)
        for piece in parser.pieces:
            if HAN.search(piece):
                hits.append((0, piece.strip()[:80]))
    return hits


@pytest.mark.parametrize("name", sorted(COMPONENTS))
def test_logic_files_have_no_hardcoded_chinese(name: str) -> None:
    problems: list[str] = []
    for relative in COMPONENTS[name].logic:
        for _line, snippet in _han_outside_comments(relative):
            problems.append(f"{relative}: {snippet}")
    assert not problems, "逻辑文件里有硬编码中文（文案应放进词典或内容包）：\n" + "\n".join(problems)


@pytest.mark.parametrize("name", sorted(COMPONENTS))
def test_logic_files_have_no_language_branches(name: str) -> None:
    """语言判断只允许出现在 lang.js（运行库）里；业务逻辑用 t()/内容包。"""
    problems: list[str] = []
    for relative in COMPONENTS[name].logic:
        if relative.endswith("/lang.js"):
            continue
        source = _read(relative)
        for number, line in enumerate(source.splitlines(), start=1):
            if LANG_BRANCH.search(_strip_js_comments(line) if relative.endswith(".js") else line):
                problems.append(f"{relative}:{number}: {line.strip()[:80]}")
    assert not problems, "业务逻辑里出现语言判断分支：\n" + "\n".join(problems)


# ---------- 内容包 ----------
@pytest.mark.parametrize("name", sorted(COMPONENTS))
def test_content_packs_isomorphic(name: str) -> None:
    content = ROOT / COMPONENTS[name].static / "content"
    packs = {"zh": content / "zh", "en": content / "en"}
    for language, pack in packs.items():
        assert (pack / "index.json").is_file(), f"{language} 内容包缺少 index.json"
    declared = {
        language: set(json.loads((pack / "index.json").read_text(encoding="utf-8")).get("missing", []))
        for language, pack in packs.items()
    }
    for language, pack in packs.items():
        for missing in declared[language]:
            assert not (pack / missing).exists(), f"{language} 内容包的 missing 声明了 {missing}，但文件存在"
    # 文件名同构：一边有的文件另一边必须有，除非在 missing 里声明
    files = {language: {path.name for path in pack.iterdir() if path.is_file()} for language, pack in packs.items()}
    only_zh = files["zh"] - files["en"] - declared["en"]
    only_en = files["en"] - files["zh"] - declared["zh"]
    assert not only_zh, f"英文内容包缺少文件：{sorted(only_zh)}（或在其 index.json 的 missing 里声明）"
    assert not only_en, f"中文内容包缺少文件：{sorted(only_en)}"


# ---------- 共享件 ----------
def _without_chapter_specific(source: str) -> str:
    """update.js 文件头的「本章差异点」块（组件键、CHANGELOG 路径等）各章不同，比对前去掉。"""
    lines = source.splitlines(keepends=True)
    kept: list[str] = []
    skipping = False
    for line in lines:
        if "本章差异点" in line:
            skipping = True
            continue
        if skipping:
            if line.strip() == "":
                skipping = False
            continue
        kept.append(line)
    return "".join(kept)


@pytest.mark.parametrize("name", sorted(COMPONENTS))
def test_shared_files_identical(name: str) -> None:
    """共享件是拷贝式分发：各章的拷贝必须与基准逐字节相同，避免各份慢慢走样。"""
    reference = sorted(COMPONENTS)[0]
    if name == reference:
        return
    problems = []
    for shared in SHARED_FILES:
        mine = _read(f"{COMPONENTS[name].static}/{shared}")
        base = _read(f"{COMPONENTS[reference].static}/{shared}")
        if shared == "update.js":
            mine, base = _without_chapter_specific(mine), _without_chapter_specific(base)
        if mine != base:
            problems.append(f"{shared} 与 {reference} 的拷贝不一致")
    assert not problems, "\n".join(problems)


# ---------- 脚本语法 ----------
@pytest.mark.parametrize("name", sorted(COMPONENTS))
def test_javascript_files_parse(name: str) -> None:
    """每个页面脚本都要能被解析：不执行脚本的测试查不出语法错误，而一个语法错误会让整页脚本失效。"""
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("需要 node 做语法检查")
    static = COMPONENTS[name].static
    scripts = [relative for relative in COMPONENTS[name].logic if relative.endswith(".js")]
    scripts += sorted(
        str(path.relative_to(ROOT)) for path in (ROOT / static / "lang").glob("*.js")
    )
    for relative in scripts:
        result = subprocess.run([node, "--check", str(ROOT / relative)], capture_output=True, text=True)
        assert result.returncode == 0, f"{relative} 有语法错误：\n{result.stderr[:400]}"
