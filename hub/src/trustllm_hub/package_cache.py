"""Short-lived loopback Simple index for Hub setup scripts.

pip still resolves dependencies and checks hashes. Only immutable wheels listed
by the configured index can be fetched through the local server.
"""
from __future__ import annotations

import hashlib
import html
import os
import re
import secrets
import shutil
import sys
import threading
import time
from contextlib import contextmanager, suppress
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import httpx

if os.name == "posix":
    import fcntl

_CHUNK = 1024 * 1024
_LIMIT = 20 * 1024**3
_HASH = re.compile(r"[0-9a-f]{64}")


def _source(env):
    if env.get("HUB_PACKAGE_CACHE") == "0" or os.name != "posix":
        return None
    # Do not shadow pip.conf, private credentials, or custom TLS/proxy settings.
    if any(env.get(k) for k in ("PIP_CONFIG_FILE", "PIP_CLIENT_CERT", "PIP_CERT",
                                "PIP_PROXY", "PIP_NO_INDEX", "PIP_NO_CACHE_DIR")):
        return None
    if not env.get("PIP_INDEX_URL"):
        home = Path.home()
        configs = [Path("/etc/pip.conf"), home / ".pip/pip.conf",
                   Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "pip/pip.conf",
                   home / "Library/Application Support/pip/pip.conf"]
        configs.extend(Path(p) / "pip/pip.conf" for p in
                       env.get("XDG_CONFIG_DIRS", "/etc/xdg").split(":"))
        if any(p.is_file() for p in configs):
            return None
    source = env.get("PIP_INDEX_URL", "https://pypi.org/simple").rstrip("/") + "/"
    parsed = urlsplit(source)
    if parsed.username is not None or parsed.query or parsed.fragment or not parsed.hostname:
        return None
    if parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1")):
        return source
    return None


class _Links(HTMLParser):
    """Keep requires-python, yanked and metadata attributes on Simple links."""

    def __init__(self, base, rewrite):
        super().__init__()
        self.base = base
        self.rewrite = rewrite
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "base" and attrs.get("href"):
            self.base = urljoin(self.base, attrs["href"])
        if tag != "a" or not attrs.get("href"):
            return
        url = urljoin(self.base, attrs["href"])
        attrs["href"] = self.rewrite(url)
        rendered = " ".join(f'{k}="{html.escape(v or "")}"' for k, v in attrs.items()
                            if k == "href" or k.startswith("data-"))
        name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
        self.rows.append(f"<a {rendered}>{html.escape(name)}</a>")


def _pip_cache(env):
    # Read only. A change to pip's http-v2 layout is just a cache miss.
    base = env.get("PIP_CACHE_DIR")
    if not base:
        default = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache")
        base = Path(env.get("XDG_CACHE_HOME") or default) / "pip"
    return Path(base).expanduser() / "http-v2"


def _verified(path, digest):
    """Return the same open descriptor we checked, even if another job evicts it."""
    try:
        stream = path.open("rb")
    except OSError:
        return None
    try:
        check = hashlib.sha256()
        for chunk in iter(lambda: stream.read(_CHUNK), b""):
            check.update(chunk)
        if check.hexdigest() == digest:
            stream.seek(0)
            return stream
    except OSError:
        pass
    stream.close()
    return None


def _trim(root, limit):
    # An open file remains readable after unlink on POSIX.
    files = sorted((p.stat().st_mtime, p.stat().st_size, p) for p in root.glob("*.whl"))
    total = 0
    for _, size, path in reversed(files):
        total += size
        if total > limit and _HASH.fullmatch(path.stem):
            path.unlink(missing_ok=True)


class _Index:
    def __init__(self, root, source, log_path, pip_cache=None):
        self.pip_cache = pip_cache
        self.root = root
        self.source = source
        self.log_path = log_path
        self.prefix = "/" + secrets.token_urlsafe(24) + "/"
        self.links = {}
        self.closed = threading.Event()
        self.client = httpx.Client(timeout=15)

    def report(self, state, name, done=0, total=0):
        try:
            with self.log_path.open("a", encoding="utf-8") as log:
                log.write(f"\n[hub-wheel] {state} {done} {total} {name}\n")
        except OSError:
            pass

    def rewrite(self, url):
        part = urlsplit(url)
        filename = part.path.rsplit("/", 1)[-1]
        digest = part.fragment.removeprefix("sha256=")
        src = urlsplit(self.source)
        same = (part.scheme, part.netloc) == (src.scheme, src.netloc)
        public = part.scheme == "https" and part.netloc == "files.pythonhosted.org"
        if not (same or public) or not part.fragment.startswith("sha256=") or not _HASH.fullmatch(digest):
            return url
        if not re.fullmatch(r"[a-zA-Z0-9._+%-]+\.whl", filename):
            return url
        upstream = part._replace(fragment="").geturl()
        key = hashlib.sha256((upstream + "#" + digest).encode()).hexdigest()
        route = f"{self.prefix}wheel/{key}/{filename}"
        self.links[route] = (upstream, digest, filename, key)
        return route + "#" + part.fragment

    def page(self, url):
        response = self.client.get(url, follow_redirects=True, headers={"Accept": "text/html"})
        response.raise_for_status()
        if response.url.scheme != urlsplit(url).scheme or "html" not in response.headers.get("content-type", ""):
            raise ValueError("Unsupported index")
        links = _Links(str(response.url), self.rewrite)
        links.feed(response.text)
        links.close()
        return ("<!doctype html><html><body>" + "\n".join(links.rows) + "</body></html>").encode()

    def wheel(self, url, digest, name, key):
        path = self.root / (key + ".whl")
        tmp = path.with_suffix(".part")
        # Never remove lock files while the service is live. flock is released
        # automatically even when a Hub process exits mid-transfer.
        with path.with_suffix(".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.report("waiting", name)
                last = time.monotonic()
                while not self.closed.wait(0.2):
                    if time.monotonic() - last >= 5:
                        with suppress(OSError):
                            self.report("waiting", name, tmp.stat().st_size)
                        last = time.monotonic()
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        continue
                else:
                    raise InterruptedError
            tmp.unlink(missing_ok=True)  # previous owner may have been killed
            cached = _verified(path, digest)
            if cached:
                with suppress(OSError):
                    os.utime(cached.fileno(), None)
            elif self.pip_cache:
                # CacheControl uses the normalized request URL, without #sha256.
                key = hashlib.sha224(url.encode()).hexdigest()
                cached = _verified(self.pip_cache.joinpath(*key[:5], key + ".body"), digest)
            if cached:
                size = os.fstat(cached.fileno()).st_size
                self.report("reused", name, size, size)
                return cached
            try:
                self.download(url, digest, name, tmp)
                tmp.replace(path)
                return path.open("rb")
            finally:
                tmp.unlink(missing_ok=True)

    def download(self, url, digest, name, tmp):
        check = hashlib.sha256()
        with self.client.stream("GET", url, timeout=30, headers={"Accept-Encoding": "identity"}) as response:
            if response.status_code != 200:
                raise ValueError("Fetch directly with pip")
            total = int(response.headers.get("content-length", "0"))
            last = 0
            with tmp.open("xb") as dest:
                for chunk in response.iter_bytes(_CHUNK):
                    if self.closed.is_set():
                        raise InterruptedError
                    dest.write(chunk)
                    check.update(chunk)
                    if time.monotonic() - last >= 1:
                        self.report("downloading", name, dest.tell(), total)
                        last = time.monotonic()
                if (total and dest.tell() != total) or check.hexdigest() != digest:
                    raise ValueError("Invalid wheel")
                self.report("downloaded", name, dest.tell(), dest.tell())


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log temporary routes or upstream query strings.

    def redirect(self, url):
        self.send_response(302)
        self.send_header("Location", url)
        self.end_headers()

    def do_GET(self):
        index = self.server.index
        path = urlsplit(self.path).path
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or not path.startswith(index.prefix):
            return self.send_error(404)
        project = path[len(index.prefix):].strip("/")
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", project):
            url = index.source + project + "/"
            try:
                data = index.page(url)
            except (httpx.HTTPError, OSError, ValueError):
                return self.redirect(url)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        link = index.links.get(path.removesuffix(".metadata"))
        if not link:
            return self.send_error(404)
        if path.endswith(".metadata"):
            part = urlsplit(link[0])
            return self.redirect(part._replace(path=part.path + ".metadata").geturl())
        try:
            stream = index.wheel(*link)
        except (httpx.HTTPError, OSError, ValueError):
            index.report("direct", link[2])
            return self.redirect(link[0])
        with stream:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
            self.end_headers()
            shutil.copyfileobj(stream, self.wfile, _CHUNK)


@contextmanager
def shared_index(env, root: Path, log_path: Path):
    """Only change the environment copy passed to a single setup subprocess."""
    index = None
    try:
        source = _source(env)
        if source:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o022:
                raise OSError("Unsafe package cache directory")
            index = _Index(root, source, log_path, _pip_cache(env))
            server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            server.index = index
            thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
            try:
                thread.start()
            except RuntimeError:
                server.server_close()
                raise
    except (OSError, ValueError, RuntimeError):
        source = None
    if not source:
        if index is not None:
            index.client.close()
        yield env
        return
    try:
        child = env.copy()
        child["PIP_INDEX_URL"] = f"http://127.0.0.1:{server.server_port}{index.prefix}"
        # The first byte is served only once the entire wheel has been verified.
        if "PIP_DEFAULT_TIMEOUT" not in env:
            child.setdefault("PIP_TIMEOUT", "1800")
        previous = env.get("no_proxy") or env.get("NO_PROXY") or ""
        if previous != "*":
            child["no_proxy"] = child["NO_PROXY"] = ",".join(filter(None, (previous, "127.0.0.1")))
        yield child
    finally:
        index.closed.set()
        server.shutdown()
        server.server_close()
        thread.join()
        index.client.close()
        with suppress(OSError):
            _trim(root, _LIMIT)
