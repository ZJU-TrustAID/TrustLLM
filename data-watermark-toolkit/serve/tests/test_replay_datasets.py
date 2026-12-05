import json
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread

import pytest

from serve import server


BOOK = "bundled-e79409f17763ea3a"
ENGLISH_BOOK = "bundled-f51bc8e8dd62c938"


@pytest.fixture
def replay_api(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROOT", tmp_path)
    folder = tmp_path / "demo/llm/webdemo"
    folder.mkdir(parents=True)
    fish = {"meta": {"dataset": "凤尾鱼观测集"}, "methods": {"legacy": {"observations": [1]}}}
    book = {
        "meta": {
            "dataset_id": BOOK,
            "dataset": "三国演义",
            "model": "Qwen3.5-4B",
            "conditions": [
                {"id": name, "fraction": fraction} for name, fraction in server.REPLAY_FRACTIONS.items()
            ],
        },
        "methods": {
            method: {"conditions": {
                name: {"fraction": fraction, "status": "pending"}
                for name, fraction in server.REPLAY_FRACTIONS.items()
            }}
            for method in server.OVERRIDES
        },
    }
    (folder / "real_demo.json").write_text(json.dumps(fish), encoding="utf-8")
    (folder / "real_demo_sanguo.json").write_text(json.dumps(book), encoding="utf-8")
    with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as http:
        thread = Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()

        def request(query=""):
            connection = HTTPConnection(*http.server_address, timeout=3)
            try:
                connection.request("GET", f"/api/replay{query}")
                response = connection.getresponse()
                assert response.getheader("Content-Type") == "application/json; charset=utf-8"
                assert response.getheader("Cache-Control") == "no-store"
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        try:
            yield request, folder, fish, book
        finally:
            http.shutdown()
            thread.join()


def test_default_and_explicit_builtin_preserve_the_legacy_payload(replay_api):
    get, _, fish, _ = replay_api
    assert get() == get("?dataset_id=builtin") == get("?path=/etc/passwd&file=chapter.yaml") == (200, fish)


def test_book_returns_only_its_pending_and_ready_conditions(replay_api):
    get, folder, fish, book = replay_api
    assert get(f"?dataset_id={BOOK}") == (200, book)
    conditions = book["methods"]["trigger_behavior"]["conditions"]
    conditions["clean"] = {
        "status": "ready",
        "fraction": 0.0,
        "p": None,
        "alpha": 1e-8,
        "evidence": {"kind": "triggers", "reference": [{"pred": "Other"}]},
        "provenance": {"dataset_id": BOOK},
    }
    (folder / "real_demo_sanguo.json").write_text(json.dumps(book), encoding="utf-8")
    assert get(f"?dataset_id={BOOK}") == (200, book)
    del conditions["clean"]["status"]
    (folder / "real_demo_sanguo.json").write_text(json.dumps(book), encoding="utf-8")
    assert get(f"?dataset_id={BOOK}") == (200, book)
    assert get() == (200, fish)


def test_english_book_replay_routes_to_its_own_snapshot(replay_api):
    get, folder, _, book = replay_api
    snapshot = {**book, "meta": {**book["meta"], "dataset_id": ENGLISH_BOOK,
                                 "dataset": "Pride and Prejudice", "language": "en"}}
    (folder / "real_demo_pride_and_prejudice.json").write_text(json.dumps(snapshot), encoding="utf-8")
    assert get(f"?dataset_id={ENGLISH_BOOK}") == (200, snapshot)
    assert get(f"?dataset_id={BOOK}") == (200, book)


@pytest.mark.parametrize("query", [
    "?dataset_id=",
    "?dataset_id=missing",
    "?dataset_id=bundled-1c996fe8be7e39fc",
    "?dataset_id=..%2F..%2Freal_demo.json",
    f"?dataset_id=builtin&dataset_id={BOOK}",
])
def test_unknown_or_ambiguous_replay_dataset_returns_400(replay_api, query):
    get, _, _, _ = replay_api
    status, response = get(query)
    assert status == 400
    assert "error" in response


@pytest.mark.parametrize("dataset_id,filename", [
    ("builtin", "real_demo.json"),
    (BOOK, "real_demo_sanguo.json"),
])
@pytest.mark.parametrize("contents", [None, "not json", "{\"meta\": {}, \"methods\": {\"x\": NaN}}",
                                     "{\"meta\": {}, \"methods\": {\"x\": 1e999}}"])
def test_missing_or_unreadable_snapshot_returns_503(replay_api, dataset_id, filename, contents):
    get, folder, _, _ = replay_api
    path = folder / filename
    if contents is None:
        path.unlink()
    else:
        path.write_text(contents, encoding="utf-8")
    status, response = get(f"?dataset_id={dataset_id}")
    assert status == 503
    assert "error" in response


def test_book_snapshot_rejects_cross_dataset_evidence_and_filled_placeholders(replay_api):
    get, folder, _, book = replay_api
    path = folder / "real_demo_sanguo.json"
    conditions = book["methods"]["canary_memory"]["conditions"]
    conditions["strong"].update(p=0.001)
    path.write_text(json.dumps(book), encoding="utf-8")
    assert get(f"?dataset_id={BOOK}")[0] == 503

    conditions["strong"].update(status="ready", evidence={"kind": "pairs", "pairs": []},
                                provenance={"dataset_id": "builtin"})
    path.write_text(json.dumps(book), encoding="utf-8")
    assert get(f"?dataset_id={BOOK}")[0] == 503

    conditions["strong"].update(evidence={"kind": "scatter", "points": []},
                                provenance={"dataset_id": BOOK})
    path.write_text(json.dumps(book), encoding="utf-8")
    assert get(f"?dataset_id={BOOK}")[0] == 503
