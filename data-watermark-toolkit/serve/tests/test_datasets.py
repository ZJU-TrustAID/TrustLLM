"""Dataset validation, immutable storage and exact per-job input snapshots."""
import hashlib
import json
import shutil
import threading
from pathlib import Path
from http.server import ThreadingHTTPServer
import urllib.error
import urllib.request

import pytest

from serve import datasets as ds


def lines(prefix, count):
    return "\n".join(json.dumps({"doc_id": f"{prefix}-{i}", "text": f"示例文本 {i}"}, ensure_ascii=False)
                     for i in range(count))


@pytest.fixture
def corpus(tmp_path):
    toolkit = tmp_path / "toolkit"
    (toolkit / "data").mkdir(parents=True)
    (toolkit / "scripts").mkdir()
    generator = Path(__file__).resolve().parents[2] / "toolkit" / "scripts" / "make_synthetic_corpus.py"
    shutil.copyfile(generator, toolkit / "scripts" / generator.name)
    (toolkit / "data" / "protected.jsonl").write_text(lines("p", 32), encoding="utf-8")
    (toolkit / "data" / "public.jsonl").write_text(lines("u", 16), encoding="utf-8")
    config = toolkit / "base.json"
    config.write_text(json.dumps({"dataset": {"path": "data/protected.jsonl", "mix_path": "data/public.jsonl"}}), encoding="utf-8")
    return toolkit, config


def test_jsonl_bom_blank_lines_and_extra_fields():
    rows = ds.parse_jsonl('\ufeff\n{"doc_id":" p ","text":"正文","metadata":{"tag":1}}\n', "文件")
    assert rows == [{"doc_id": "p", "text": "正文"}]


def test_unicode_line_separator_inside_json_string_is_preserved():
    text = "第一段\u2028第二段\u2029第三段"
    raw = json.dumps({"doc_id": "p", "text": text}, ensure_ascii=False) + "\r\n"
    assert ds.parse_jsonl(raw, "文件")[0]["text"] == text


def test_escaped_unpaired_surrogate_reports_the_jsonl_line():
    with pytest.raises(ValueError, match="第 1 行.*UTF-8"):
        ds.parse_jsonl('{"doc_id":"p","text":"\\ud800"}', "文件")


@pytest.mark.parametrize("raw, message", [
    ('{"doc_id":"x","text":null}', "text"),
    ('{"doc_id":7,"text":"正文"}', "doc_id"),
    ('{"doc_id":"x","text":"  "}', "text"),
    ('[]', "对象"),
    ('{"doc_id":"x","text":"a"}\n{"doc_id":"x","text":"b"}', "重复"),
    ('{"doc_id":"x","text":"a"}\ninvalid', "第 2 行"),
])
def test_bad_jsonl_is_rejected_with_location(raw, message):
    with pytest.raises(ValueError, match=message):
        ds.parse_jsonl(raw, "待保护文件")


def test_file_and_record_limits(monkeypatch):
    monkeypatch.setattr(ds, "MAX_FILE_BYTES", 20)
    with pytest.raises(ValueError, match="文件限制"):
        ds.parse_jsonl(lines("p", 2), "文件")
    monkeypatch.setattr(ds, "MAX_FILE_BYTES", 10000)
    monkeypatch.setattr(ds, "MAX_ROWS", 2)
    with pytest.raises(ValueError, match="记录限制"):
        ds.parse_jsonl(lines("p", 3), "文件")


def test_import_rejects_cross_corpus_ids_without_partial_dataset(corpus):
    toolkit, _ = corpus
    with pytest.raises(ValueError, match="不可重复"):
        ds.import_dataset({"protected_jsonl": lines("p", 2), "public_jsonl": lines("p", 1)}, toolkit)
    assert not (toolkit / "work" / "datasets").exists()


def test_import_selection_snapshot_and_source_unchanged(corpus, tmp_path):
    toolkit, config = corpus
    original = (toolkit / "data" / "protected.jsonl").read_bytes()
    dataset = ds.import_dataset({"name": "自己的语料", "protected_jsonl": lines("own", 8),
                                 "public_jsonl": lines("public", 4)}, toolkit)
    selection, summary = ds.resolve_selection(dataset["id"], toolkit, config)
    assert summary["name"] == "自己的语料"
    assert summary["protected_count"] == 8
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    snapshot = ds.snapshot_selection(selection, summary, job_dir)
    manifest = json.loads((job_dir / "dataset" / "dataset.json").read_text(encoding="utf-8"))
    raw = Path(snapshot["path"]).read_bytes()
    assert manifest["files"]["protected.jsonl"]["sha256"] == hashlib.sha256(raw).hexdigest()
    # A later external change to the source cannot alter a submitted experiment.
    Path(selection["path"]).write_text(lines("other", 5), encoding="utf-8")
    assert Path(snapshot["path"]).read_bytes() == raw
    assert (toolkit / "data" / "protected.jsonl").read_bytes() == original
    assert ds.list_datasets(toolkit, config)["default_id"] == "builtin"


def test_synthesis_is_reproducible_and_persists_separate_datasets(corpus):
    toolkit, config = corpus
    body = {"seed": 17, "protected_count": 96, "public_count": 50}
    first = ds.generate_dataset(body, toolkit)
    second = ds.generate_dataset(body, toolkit)
    third = ds.generate_dataset({**body, "seed": 18}, toolkit)
    assert first["id"] != second["id"]
    assert first["files"] == second["files"]
    assert first["files"] != third["files"]
    assert first["protected_count"] == 96 and first["public_count"] == 50
    assert len(ds.list_datasets(toolkit, config)["datasets"]) == 4


@pytest.mark.parametrize("field,value", [("seed", -1), ("seed", True), ("protected_count", 1),
                                        ("public_count", 0), ("public_count", 1.5), ("public_count", 1001)])
def test_synthesis_counts_and_seed_must_be_bounded_integers(corpus, field, value):
    with pytest.raises(ValueError, match="整数"):
        ds.generate_dataset({field: value}, corpus[0])


@pytest.mark.parametrize("dataset_id", ["../outside", "import-../x", "/tmp", {}, "not-found"])
def test_selection_rejects_untrusted_ids(corpus, dataset_id):
    with pytest.raises(ValueError, match="编号无效"):
        ds.resolve_selection(dataset_id, *corpus)


def test_builtin_and_templates_follow_import_contract(corpus):
    selection, summary = ds.resolve_selection("builtin", *corpus)
    assert summary["protected_count"] == 32
    assert Path(selection["path"]).is_absolute()
    protected = ds.parse_jsonl(ds.template("protected"), "模板", 2)
    public = ds.parse_jsonl(ds.template("public"), "模板")
    ds._pair(protected, public)
    assert len(protected) == 32 and len(public) == 16
    assert ds.schema()["required"] == ["doc_id", "text"]


def test_dataset_http_import_generate_select_download_and_validation(corpus, monkeypatch):
    from serve import server as srv

    toolkit, config = corpus
    monkeypatch.setattr(srv, "TOOLKIT", toolkit)
    monkeypatch.setattr(srv, "BASE_CONFIG", config)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_port}"

    def call(path, payload=None):
        request = urllib.request.Request(base + path)
        if payload is not None:
            request.data = json.dumps(payload).encode("utf-8")
            request.add_header("Content-Type", "application/json")
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            return response.status, response.headers, response.read()

    try:
        assert json.loads(call("/api/datasets")[2])["datasets"][0]["id"] == "builtin"
        status, _, raw = call("/api/datasets/import", {"name": "导入语料", "protected_jsonl": lines("own", 32),
                                                     "public_jsonl": lines("background", 16)})
        assert status == 200
        selected = json.loads(raw)
        status, headers, raw = call(f'/api/datasets/{selected["id"]}/download?kind=protected')
        assert status == 200 and "attachment" in headers["Content-Disposition"]
        assert len(ds.parse_jsonl(raw.decode("utf-8"), "下载")) == 32
        status, _, raw = call("/api/datasets/generate", {"seed": 19, "protected_count": 40, "public_count": 20})
        assert status == 200 and json.loads(raw)["protected_count"] == 40
        assert len(json.loads(call("/api/datasets")[2])["datasets"]) == 3
        assert json.loads(call("/api/datasets/schema")[2])["encoding"] == "UTF-8"
        assert len(ds.parse_jsonl(call("/api/datasets/template?kind=protected")[2].decode(), "模板")) == 32
        status, _, raw = call("/api/datasets/import", {"protected_jsonl": "invalid", "public_jsonl": lines("u", 1)})
        assert status == 400 and "第 1 行" in json.loads(raw)["error"]
        assert call("/api/datasets/%2E%2E/download")[0] == 400
        assert call("/api/datasets/template?kind=invalid")[0] == 400
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)
