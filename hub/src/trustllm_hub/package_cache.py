"""Short-lived loopback Simple index for Hub setup scripts.

pip still resolves dependencies and checks hashes. Only immutable wheels listed
by the configured index can be fetched through the local server.
"""
from __future__ import annotations

import configparser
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


def _config_files(env):
    """Global and user files in pip precedence order, before Conda env creation."""
    home = Path(env.get("HOME") or Path.home())
    if sys.platform == "darwin":
        yield Path("/Library/Application Support/pip/pip.conf")
        user = home / "Library/Application Support/pip"
        if not user.is_dir():
            user = home / ".config/pip"
    else:
        for directory in (env.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(os.pathsep):
            if directory:
                yield Path(directory) / "pip/pip.conf"
        yield Path("/etc/pip.conf")
        user = Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "pip"
    yield home / ".pip/pip.conf"
    yield user / "pip.conf"


def _install_options(env):
    # Read only. An unreadable file must not silently switch the user to PyPI.
    parser = configparser.RawConfigParser()
    parser.optionxform = lambda key: key.lower().replace("_", "-").removeprefix("--")
    for filename in _config_files(env):
        try:
            with filename.open(encoding="utf-8") as stream:
                parser.read_file(stream)
        except FileNotFoundError:
            continue
    options = {}
    for section in ("global", "install"):
        if parser.has_section(section):
            options.update((k, v) for k, v in parser.items(section) if v)
    for key, value in env.items():
        if key.startswith("PIP_") and value:
            options[key[4:].lower().replace("_", "-")] = value
    return options


def _resolve(env):
    if env.get("HUB_PACKAGE_CACHE") == "0":
        return None, "HUB_PACKAGE_CACHE=0"
    if os.name != "posix":
        return None, "当前平台不支持文件锁"
    if env.get("PIP_CONFIG_FILE"):
        return None, "指定了 PIP_CONFIG_FILE"
    try:
        options = _install_options(env)
    except (OSError, configparser.Error, UnicodeError):
        return None, "无法读取或解析 pip.conf"
    for key in ("client-cert", "cert", "proxy", "no-index", "no-cache-dir"):
        if options.get(key):
            return None, f"pip 使用了 {key} 配置"
    source = options.get("index-url", "https://pypi.org/simple").rstrip("/") + "/"
    try:
        parsed = urlsplit(source)
        host = parsed.hostname
        if parsed.username is not None or parsed.query or parsed.fragment:
            return None, "软件源包含认证或查询信息"
        if not host or parsed.port == 0 or any(c.isspace() for c in source):
            return None, "软件源地址无效"
    except ValueError:
        return None, "软件源地址无效"
    if parsed.scheme != "https" and not (parsed.scheme == "http" and host in ("localhost", "127.0.0.1")):
        return None, "软件源协议不支持协调缓存"
    options["index-url"] = source
    return options, ""


def _log_cache(path, message):
    # Never include raw URLs, parser exceptions, configuration values or credentials.
    with suppress(OSError):
        with path.open("a", encoding="utf-8") as log:
            log.write(f"\n[hub-cache] {message}\n")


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


def _pip_cache(env, options):
    # Read only. A change to pip's http-v2 layout is just a cache miss.
    base = options.get("cache-dir")
    if not base:
        home = Path(env.get("HOME") or Path.home())
        if sys.platform == "darwin":
            base = home / "Library/Caches/pip"
        else:
            base = Path(env.get("XDG_CACHE_HOME") or home / ".cache") / "pip"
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
        options, reason = _resolve(env)
        if options:
            source = options["index-url"]
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o022:
                raise OSError("Unsafe package cache directory")
            index = _Index(root, source, log_path, _pip_cache(env, options))
            server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            server.index = index
            thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
            try:
                thread.start()
            except RuntimeError:
                server.server_close()
                raise
    except (OSError, ValueError, RuntimeError):
        options, reason = None, "缓存目录或本地索引服务不可用"
    if not options:
        _log_cache(log_path, f"未启用共享依赖缓存，沿用原生 pip（{reason}）")
        if index is not None:
            index.client.close()
        yield env
        return
    try:
        _log_cache(log_path, f"已启用共享依赖缓存，软件源 {urlsplit(source).hostname}，缓存目录 {root}")
        child = env.copy()
        child["PIP_INDEX_URL"] = f"http://127.0.0.1:{server.server_port}{index.prefix}"
        # The first byte is served only once the entire wheel has been verified.
        if not (options.get("timeout") or options.get("default-timeout")):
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
