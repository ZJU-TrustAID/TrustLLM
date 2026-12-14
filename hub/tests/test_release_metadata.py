import io
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from trustllm_hub import release_metadata
from trustllm_hub.app import create_app
from trustllm_hub.config import HubConfig


def test_local_release_routes(tmp_path, monkeypatch):
    requests = []

    def upstream(req, timeout):
        assert timeout == 15
        url = urlsplit(req.full_url)
        requests.append((url.path, parse_qs(url.query)))
        return io.BytesIO(b'{"hub":"1.0.2","changelog":"notes"}')

    monkeypatch.setattr(release_metadata, "urlopen", upstream)
    with TestClient(create_app(HubConfig(tmp_path, tmp_path / "hub", {}))) as client:
        for user in ("install-0001", "install-0002"):
            assert client.get(f"/api/check-update?v=1.0.1&i={user}&c=alignment").json() == {"hub": "1.0.2"}
            assert requests[-1] == ("/api/toolkit/versions/", {"c": ["hub"], "i": [user], "v": ["1.0.1"]})
        assert client.get("/api/changelog?from=1.0.1&to=1.0.2&lang=en").json()["changelog"] == "notes"
        assert requests[-1][0] == "/api/toolkit/changelog/"
        assert client.get("/api/changelog?from=bad&to=1.0.2").status_code == 400
        assert len(requests) == 3


def test_timeout(monkeypatch):
    def timeout(*args, **kwargs):
        raise TimeoutError()

    monkeypatch.setattr(release_metadata, "urlopen", timeout)
    assert release_metadata.metadata("/api/check-update", "") == (504, {"error": "SITE_TIMEOUT"})
