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


def test_custom_upload_is_registered_after_import(corpus):
    toolkit, config = corpus
    default = ds.default_upload_directory(toolkit)
    target = default + "/collections/course one"
    metadata = ds.import_dataset({"protected_jsonl": lines("p", 2), "target_dir": target}, toolkit)
    storage_path = f"{target}/{metadata['id']}/protected.jsonl"
    assert metadata["target_dir"] == target
    assert metadata["storage_path"] == storage_path
    selection, summary = ds.resolve_selection(metadata["id"], toolkit, config)
    assert Path(selection["path"]) == toolkit.parent / storage_path
    assert summary["id"] == metadata["id"]
    assert any(row["id"] == metadata["id"] for row in ds.list_datasets(toolkit, config)["datasets"])
    assert ds.rename_dataset(metadata["id"], {"name": "New name"}, toolkit, config)["name"] == "New name"


@pytest.mark.parametrize("target", ["/tmp/x", "toolkit/work/dataset", "toolkit/work/datasets/../other",
                                    "toolkit/work/datasets/import-0123456789abcdef/other",
                                    r"toolkit/work/datasets\nested", 12])
def test_invalid_upload_target_is_rejected(corpus, target):
    toolkit, _ = corpus
    with pytest.raises(ValueError, match="目标路径"):
        ds.import_dataset({"protected_jsonl": lines("p", 2), "target_dir": target}, toolkit)


def test_upload_and_download_refuse_symlink_paths(corpus):
    toolkit, config = corpus
    outside = toolkit.parent / "outside"
    outside.mkdir()
    registry = toolkit.parent / ds.default_upload_directory(toolkit)
    registry.mkdir(parents=True)
    try:
        (registry / "alias").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"directory symlinks unavailable: {exc}")
    with pytest.raises(ValueError, match="目标路径"):
        ds.import_dataset({"protected_jsonl": lines("p", 2),
                           "target_dir": ds.default_upload_directory(toolkit) + "/alias"}, toolkit)
    assert not list(outside.iterdir())
    data = ds.import_dataset({"protected_jsonl": lines("p", 2)}, toolkit)
    stored = toolkit.parent / data["storage_path"]
    target = outside / "protected.jsonl"
    stored.replace(target)
    stored.symlink_to(target)
    with pytest.raises(ValueError, match="数据集路径无效"):
        ds.resolve_selection(data["id"], toolkit, config)
    assert all(row["id"] != data["id"] for row in ds.list_datasets(toolkit, config)["datasets"])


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
    config = toolkit / "base.json"
    config.write_text(json.dumps({"dataset": {"path": "data/protected.jsonl", "mix_path": "data/public.jsonl"}}), encoding="utf-8")
    return toolkit, config


@pytest.fixture
def bundled_corpus(corpus):
    toolkit, _ = corpus
    dataset_id = "bundled-0123456789abcdef"
    folder = toolkit / "data" / "datasets" / dataset_id
    folder.mkdir(parents=True)
    (folder / "protected.jsonl").write_text(lines("book-p", 3), encoding="utf-8")
    (folder / "public.jsonl").write_text(lines("book-u", 1), encoding="utf-8")
    metadata = {"id": dataset_id, "source": "bundled", "name": "章回小说",
                "protected_count": 3, "public_count": 1, "created_at": "2026-12-01T00:00:00+00:00"}
    (folder / "dataset.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
    return folder, metadata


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


def test_import_needs_only_protected_text_and_does_not_store_legacy_public_field(corpus):
    toolkit, _ = corpus
    metadata = ds.import_dataset({"protected_jsonl": lines("p", 2), "public_jsonl": "obsolete"}, toolkit)
    folder = toolkit / "work" / "datasets" / metadata["id"]
    assert metadata["protected_count"] == 2
    assert "public_count" not in metadata
    assert set(metadata["files"]) == {"protected.jsonl"}
    assert set(path.name for path in folder.iterdir()) == {"protected.jsonl", "dataset.json"}


def test_import_selection_snapshot_and_source_unchanged(corpus, tmp_path):
    toolkit, config = corpus
    original = (toolkit / "data" / "protected.jsonl").read_bytes()
    dataset = ds.import_dataset({"name": "自己的语料", "protected_jsonl": lines("own", 8)}, toolkit)
    selection, summary = ds.resolve_selection(dataset["id"], toolkit, config)
    assert summary["name"] == "自己的语料"
    assert summary["protected_count"] == 8
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    snapshot = ds.snapshot_selection(selection, summary, job_dir)
    manifest = json.loads((job_dir / "dataset" / "dataset.json").read_text(encoding="utf-8"))
    raw = Path(snapshot["path"]).read_bytes()
    assert manifest["files"]["protected.jsonl"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert set(snapshot) == {"path"}
    assert set(manifest["files"]) == {"protected.jsonl"}
    assert "public_count" not in manifest
    assert not (job_dir / "dataset" / "public.jsonl").exists()
    # A later external change to the source cannot alter a submitted experiment.
    Path(selection["path"]).write_text(lines("other", 5), encoding="utf-8")
    assert Path(snapshot["path"]).read_bytes() == raw
    assert (toolkit / "data" / "protected.jsonl").read_bytes() == original
    assert ds.list_datasets(toolkit, config)["default_id"] == "builtin"


def test_bundled_selection_is_read_only_and_uses_only_the_bundled_root(corpus, bundled_corpus, tmp_path):
    toolkit, config = corpus
    folder, metadata = bundled_corpus
    dataset_id = metadata["id"]
    selection, summary = ds.resolve_selection(dataset_id, toolkit, config)
    assert summary == {key: value for key, value in metadata.items() if key != "public_count"}
    assert set(selection) == {"path"}
    assert Path(selection["path"]).parent == folder.resolve()
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    snapshot = ds.snapshot_selection(selection, summary, job_dir)
    assert Path(snapshot["path"]).read_bytes() == (folder / "protected.jsonl").read_bytes()
    (folder / "public.jsonl").unlink()
    assert ds.resolve_selection(dataset_id, toolkit, config) == (selection, summary)
    with pytest.raises(ValueError, match="只能重命名"):
        ds.rename_dataset(dataset_id, {"name": "不改名"}, toolkit, config)
    wrong_root = toolkit / "work" / "datasets" / dataset_id
    wrong_root.parent.mkdir(parents=True)
    folder.rename(wrong_root)
    with pytest.raises(ValueError, match="不存在"):
        ds.resolve_selection(dataset_id, toolkit, config)
    assert [item["id"] for item in ds.list_datasets(toolkit, config)["datasets"]] == ["builtin"]


def test_synthesis_is_reproducible_and_persists_separate_datasets(corpus):
    toolkit, config = corpus
    body = {"seed": 17, "protected_count": 96}
    first = ds.generate_dataset(body, toolkit)
    second = ds.generate_dataset(body, toolkit)
    third = ds.generate_dataset({**body, "seed": 18}, toolkit)
    assert first["id"] != second["id"]
    assert first["files"] == second["files"]
    assert first["files"] != third["files"]
    assert first["protected_count"] == 96 and "public_count" not in first
    assert set(first["files"]) == {"protected.jsonl"}
    assert len(ds.list_datasets(toolkit, config)["datasets"]) == 4


@pytest.mark.parametrize("source", ["import", "synthetic"])
def test_rename_changes_only_metadata_name_and_keeps_corpus_hashes(corpus, source):
    toolkit, config = corpus
    metadata = (ds.generate_dataset({"seed": 17, "protected_count": 32}, toolkit)
                if source == "synthetic" else ds.import_dataset(
                    {"protected_jsonl": lines("own", 8)}, toolkit))
    selection, _ = ds.resolve_selection(metadata["id"], toolkit, config)
    folder = Path(selection["path"]).parent
    target = folder / "dataset.json"
    original = json.loads(target.read_text(encoding="utf-8"))
    original["provenance"] = {"note": "保留未知元信息", "values": [1, 2]}
    target.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
    hashes = {key: hashlib.sha256(Path(path).read_bytes()).hexdigest() for key, path in selection.items()}
    renamed = ds.rename_dataset(metadata["id"], {"name": "  近海凤尾鱼资源调查集  "}, toolkit, config)
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved == renamed and saved["name"] == "近海凤尾鱼资源调查集"
    assert {key: value for key, value in saved.items() if key != "name"} == {
        key: value for key, value in original.items() if key != "name"}
    assert hashes == {key: hashlib.sha256(Path(path).read_bytes()).hexdigest() for key, path in selection.items()}
    assert not list(folder.glob(".dataset-name-*.tmp"))


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "   "}, {"name": None},
                                  {"name": 7}, {"name": "a" * 81}])
def test_rename_requires_a_valid_explicit_name_and_preserves_metadata(corpus, body):
    toolkit, config = corpus
    metadata = ds.import_dataset({"protected_jsonl": lines("own", 2)}, toolkit)
    selection, _ = ds.resolve_selection(metadata["id"], toolkit, config)
    target = Path(selection["path"]).parent / "dataset.json"
    original = target.read_bytes()
    with pytest.raises(ValueError, match="名称"):
        ds.rename_dataset(metadata["id"], body, toolkit, config)
    assert target.read_bytes() == original


@pytest.mark.parametrize("dataset_id", ["builtin", "../outside", "import-../x"])
def test_rename_rejects_builtin_and_untrusted_ids(corpus, dataset_id):
    with pytest.raises(ValueError, match="只能重命名"):
        ds.rename_dataset(dataset_id, {"name": "新名称"}, *corpus)


def test_failed_atomic_rename_leaves_original_metadata_and_no_partial_file(corpus, monkeypatch):
    toolkit, config = corpus
    metadata = ds.import_dataset({"protected_jsonl": lines("own", 2)}, toolkit)
    selection, _ = ds.resolve_selection(metadata["id"], toolkit, config)
    target = Path(selection["path"]).parent / "dataset.json"
    original = target.read_bytes()

    def fail_replace(*args):
        raise OSError("atomic replacement denied")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="atomic replacement denied"):
        ds.rename_dataset(metadata["id"], {"name": "新名称"}, toolkit, config)
    assert target.read_bytes() == original
    assert not list(target.parent.glob(".dataset-name-*.tmp"))


@pytest.mark.parametrize("field,value", [("seed", -1), ("seed", True), ("protected_count", 1),
                                        ("protected_count", True), ("protected_count", 1.5), ("protected_count", 1001)])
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
    assert "public_count" not in summary
    assert set(selection) == {"path"}
    assert Path(selection["path"]).is_absolute()
    protected = ds.parse_jsonl(ds.template("protected"), "模板", 2)
    assert len(protected) == 32
    with pytest.raises(ValueError, match="kind"):
        ds.template("public")
    assert ds.schema()["required"] == ["doc_id", "text"]
    assert "public_min" not in ds.schema()["limits"]


def test_dataset_http_import_generate_select_download_and_validation(corpus, bundled_corpus, monkeypatch):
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
        initial = json.loads(call("/api/datasets")[2])
        bundle = bundled_corpus[1]
        assert [row["id"] for row in initial["datasets"]] == ["builtin", bundle["id"]]
        assert initial["default_id"] == "builtin"
        status, headers, raw = call(f'/api/datasets/{bundle["id"]}/download?kind=protected')
        assert status == 200 and "attachment" in headers["Content-Disposition"]
        assert raw == (bundled_corpus[0] / "protected.jsonl").read_bytes()
        assert call(f'/api/datasets/{bundle["id"]}/name', {"name": "不可修改"})[0] == 400
        status, _, raw = call("/api/datasets/import", {"name": "导入语料", "protected_jsonl": lines("own", 32)})
        assert status == 200
        selected = json.loads(raw)
        status, _, raw = call(f'/api/datasets/{selected["id"]}/name', {"name": "自有行业文本集"})
        assert status == 200
        renamed = json.loads(raw)
        assert renamed == {**selected, "name": "自有行业文本集"}
        assert call(f'/api/datasets/{selected["id"]}/name', {"name": " "})[0] == 400
        assert call('/api/datasets/builtin/name', {"name": "不可修改"})[0] == 400
        status, headers, raw = call(f'/api/datasets/{selected["id"]}/download?kind=protected')
        assert status == 200 and "attachment" in headers["Content-Disposition"]
        assert len(ds.parse_jsonl(raw.decode("utf-8"), "下载")) == 32
        assert call(f'/api/datasets/{selected["id"]}/download?kind=public')[0] == 400
        status, _, raw = call("/api/datasets/generate", {"seed": 19, "protected_count": 40})
        assert status == 200 and json.loads(raw)["protected_count"] == 40
        entries = json.loads(call("/api/datasets")[2])["datasets"]
        assert {row["source"] for row in entries} == {"builtin", "bundled", "import", "synthetic"}
        assert json.loads(call("/api/datasets/schema")[2])["encoding"] == "UTF-8"
        assert len(ds.parse_jsonl(call("/api/datasets/template?kind=protected")[2].decode(), "模板")) == 32
        assert call("/api/datasets/template?kind=public")[0] == 400
        status, _, raw = call("/api/datasets/import", {"protected_jsonl": "invalid"})
        assert status == 400 and "第 1 行" in json.loads(raw)["error"]
        assert call("/api/datasets/%2E%2E/download")[0] == 400
        assert call("/api/datasets/template?kind=invalid")[0] == 400
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)
