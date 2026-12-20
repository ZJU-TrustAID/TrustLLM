"""Exercise the real pip CLI against a local, counted Simple index. No Internet."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import os
import subprocess
import sys
import threading
import time
from zipfile import ZipFile

import httpx
import pytest

from trustllm_hub.install_progress import InstallJob
from trustllm_hub.package_cache import _Index, _source, _trim, shared_index

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX advisory locks")
NAME = "hubfixture-1.0-py3-none-any.whl"


def make_wheel():
    buf = BytesIO()
    with ZipFile(buf, "w") as wheel:
        wheel.writestr("hubfixture.py", "installed = True\n")
        prefix = "hubfixture-1.0.dist-info/"
        wheel.writestr(prefix + "METADATA", "Metadata-Version: 2.1\nName: hubfixture\nVersion: 1.0\n")
        wheel.writestr(prefix + "WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr(prefix + "RECORD", "".join(name + ",,\n" for name in wheel.namelist()))
    return buf.getvalue()


@pytest.fixture
def upstream(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")
    data = make_wheel()
    digest = hashlib.sha256(data).hexdigest()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/simple/hubfixture/":
                body = (f'<a data-requires-python="&gt;=3" href="../../{NAME}#sha256={digest}">'
                        f'{NAME}</a>').encode()
                mime = "text/html"
            elif self.path == "/" + NAME:
                self.server.requests.append(time.monotonic())
                self.server.allow.wait(10)
                body = self.server.body
                mime = "application/octet-stream"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Type", mime)
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.requests = []
        server.body = data
        server.allow = threading.Event()
        server.allow.set()
        server.url = f"http://127.0.0.1:{server.server_port}/simple/"
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.allow.set()
            server.shutdown()
            thread.join()


def test_concurrent_pip_installs_and_later_reuse(tmp_path, upstream):
    root = tmp_path / "cache"
    upstream.allow.clear()

    def install(i):
        target = tmp_path / str(i)
        env = {"PIP_INDEX_URL": upstream.url, "NO_PROXY": "*", "PATH": os.environ["PATH"],
               "HOME": str(tmp_path), "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
        with shared_index(env, root, tmp_path / f"{i}.log") as child:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--no-deps", "--no-cache-dir",
                 "--target", str(target), "hubfixture==1.0"],
                env=child, capture_output=True, text=True, timeout=30)
            assert result.returncode == 0, result.stdout + result.stderr
            assert (target / "hubfixture.py").is_file()

    with ThreadPoolExecutor(3) as pool:
        futures = [pool.submit(install, i) for i in range(3)]
        try:
            for _ in range(160):
                if sum("waiting" in p.read_text() for p in tmp_path.glob("*.log")) == 2:
                    break
                time.sleep(0.05)
        finally:
            upstream.allow.set()
        for future in futures:
            future.result()
    install(3)
    assert len(upstream.requests) == 1
    logs = "".join(p.read_text() for p in tmp_path.glob("*.log"))
    assert logs.count("waiting") >= 2
    assert logs.count("reused") == 3
    assert not list(root.glob("*.part"))
    path, = root.glob("*.whl")
    path.write_bytes(b"corrupt")
    install(4)
    assert len(upstream.requests) == 2
    assert path.read_bytes() == upstream.body
    _trim(root, 0)
    assert not path.exists()


def test_failed_transfer_releases_lock(tmp_path, upstream):
    index = _Index(tmp_path, upstream.url, tmp_path / "job.log")
    data = upstream.body
    link = index.rewrite(upstream.url + "../" + NAME + "#sha256=" + hashlib.sha256(data).hexdigest())
    args = index.links[link.split("#")[0]]
    upstream.body = b"incomplete"
    with pytest.raises(ValueError, match="Invalid wheel"):
        index.wheel(*args)
    assert not list(tmp_path.glob("*.part")) and not list(tmp_path.glob("*.whl"))
    upstream.body = data
    with index.wheel(*args) as stream:
        assert stream.read() == data


def test_different_wheels_do_not_wait_for_each_other(tmp_path, monkeypatch):
    index = _Index(tmp_path, "https://pypi.org/simple/", tmp_path / "job.log")
    barrier = threading.Barrier(2, timeout=3)

    def download(url, digest, name, tmp):
        barrier.wait()
        tmp.write_bytes(name.encode())

    monkeypatch.setattr(index, "download", download)

    def fetch(name):
        url = f"https://files.pythonhosted.org/{name}.whl#sha256=" + "a" * 64
        path = index.rewrite(url).split("#")[0]
        with index.wheel(*index.links[path]) as stream:
            return stream.read()

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(fetch, ["first", "second"])) == [b"first.whl", b"second.whl"]


def test_passthrough_and_restricted_routes(tmp_path, upstream):
    for env in ({"HUB_PACKAGE_CACHE": "0"}, {"PIP_CONFIG_FILE": "/tmp/pip.conf"},
                {"PIP_INDEX_URL": "https://foo:bar@example.org/simple/"}):
        assert _source(env) is None
    index = _Index(tmp_path, upstream.url, tmp_path / "job.log")
    for url in (upstream.url + NAME, upstream.url + "x.tar.gz#sha256=" + "b" * 64,
                "https://other.invalid/x.whl#sha256=" + "b" * 64):
        assert index.rewrite(url) == url
    with shared_index({"PIP_INDEX_URL": upstream.url}, tmp_path, tmp_path / "job.log") as env:
        url = env["PIP_INDEX_URL"]
        assert httpx.get(url + "wheel/unknown/file.whl").status_code == 404
        assert httpx.get(url + "unknown/").headers["location"] == upstream.url + "unknown/"


def test_install_progress(tmp_path):
    job = InstallJob(tmp_path / "install.log")
    job.parse("[hub-wheel] waiting 0 0 torch.whl")
    assert job.step == 4 and "waiting" in job.detail and job.percent is None
    job.parse("[hub-wheel] downloading 1000000 4000000 torch.whl")
    assert job.percent == 25
    job.parse("[hub-wheel] reused 4000000 4000000 torch.whl")
    assert job.percent == 100 and "4.0 MB" in job.detail
    assert job.snapshot()["reused_bytes"] == 4000000


def test_existing_pip_cache_is_read_only_and_verified(tmp_path, upstream):
    pip_cache = tmp_path / "http-v2"
    index = _Index(tmp_path, upstream.url, tmp_path / "job.log", pip_cache)
    url = upstream.url.removesuffix("simple/") + NAME
    key = hashlib.sha224(url.encode()).hexdigest()
    body = pip_cache.joinpath(*key[:5], key + ".body")
    body.parent.mkdir(parents=True)
    body.write_bytes(upstream.body)
    route = index.rewrite(url + "#sha256=" + hashlib.sha256(upstream.body).hexdigest())
    args = index.links[route.split("#")[0]]
    with index.wheel(*args) as stream:
        assert stream.read() == upstream.body
    assert not upstream.requests and not list(tmp_path.glob("*.whl"))
    body.write_bytes(b"truncated")
    with index.wheel(*args) as stream:
        assert stream.read() == upstream.body
    assert len(upstream.requests) == 1 and body.read_bytes() == b"truncated"
