"""Translation coverage, shared copies and syntax of the shipped frontend."""
import ast
import json
from pathlib import Path
import re
import shutil
from string import Formatter
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/'src/guardrail_toolkit'
STATIC=PACKAGE/'static'
HAN=re.compile(r'[\u4e00-\u9fff]')


def dictionary(path, language):
    pattern=r'window\.UI_TEXT\.'+language+r'\s*=\s*Object\.assign\([^\n]*, (\{.*?\n\})\);'
    value=re.search(pattern,path.read_text(),re.S)[1]
    return json.loads(re.sub(r',\s*}$', '\n}', value))


def test_ui_dictionary_coverage():
    zh=dictionary(STATIC/'lang/zh.js','zh');en=dictionary(STATIC/'lang/en.js','en')
    shared=dictionary(STATIC/'lang/shared.js','zh')
    assert zh.keys()==en.keys()
    assert shared.keys()==dictionary(STATIC/'lang/shared.js','en').keys()
    assert not zh.keys() & shared.keys()
    assert not any(HAN.search(text) for text in en.values())
    known=zh.keys() | shared.keys();used=set()
    for name in ['index.html','api.html','app.js','mode.js','replay.js','environment.js','page-lang.js','env-card.js','update.js']:
        source=(STATIC/name).read_text()
        used.update(re.findall(r'\b(?:t|tf|tr)\("([^"]+)"',source))
        used.update(re.findall(r'data-text(?:-title|-placeholder|-aria-label)?="([^"]+)"',source))
    used={key for key in used if not key.endswith(".")}
    assert used<=known,used-known


def test_server_messages_and_placeholders():
    messages={language:json.loads((PACKAGE/'messages'/f'{language}.json').read_text()) for language in ['zh','en']}
    assert messages['zh'].keys()==messages['en'].keys()
    fields=lambda text:{(field,spec,conversion) for _,field,spec,conversion in Formatter().parse(text) if field is not None}
    for key,english in messages['en'].items():
        assert not HAN.search(english),key
        assert fields(english)==fields(messages['zh'][key]),key
    assert len([key for key in messages['en'] if key.startswith('risk.')])==29
    used=set()
    for file in PACKAGE.glob('*.py'):
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='tr' and node.args and isinstance(node.args[0],ast.Constant):used.add(node.args[0].value)
    assert used<=messages['en'].keys(),used-messages['en'].keys()


def test_shared_components_are_identical():
    reference=ROOT.parent/'hallucination/web_demo/static'
    if not reference.is_dir():pytest.skip('Standalone installation without reference checkout')
    for name in ['lang.js','lang/shared.js','env-card.js']:
        assert (STATIC/name).read_bytes()==(reference/name).read_bytes()
    normalize=lambda source:re.sub(r'  // ↓ 本章差异点[^\n]*\n.*?\n\n','',source,flags=re.S)
    assert normalize((STATIC/'update.js').read_text())==normalize((reference/'update.js').read_text())


def test_frontend_scripts_parse():
    node=shutil.which('node')
    if not node:pytest.skip('Node is required for script syntax checks')
    for path in list(STATIC.glob('*.js'))+list((STATIC/'lang').glob('*.js')):
        result=subprocess.run([node,'--check',str(path)],text=True,capture_output=True)
        assert result.returncode==0,result.stderr
