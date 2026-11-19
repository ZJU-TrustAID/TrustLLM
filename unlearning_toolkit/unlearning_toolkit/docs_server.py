"""Read-only documentation server for the unlearning toolkit."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

import yaml

from . import LOSSES, METHODS


ROOT = Path(__file__).resolve().parent.parent
STATIC_ROOT = Path(__file__).resolve().parent / "docs_static"
EXAMPLES_ROOT = Path(__file__).resolve().parent / "docs_examples"


def source_files() -> dict[str, Path]:
    package_root = ROOT / "unlearning_toolkit"
    paths = [
        ROOT / "README.md",
        ROOT / "pyproject.toml",
        *package_root.glob("*.py"),
        *ROOT.glob("configs/**/*.yaml"),
    ]
    return {path.relative_to(ROOT).as_posix(): path for path in paths if path.is_file()}


def build_catalog() -> dict[str, dict]:
    files = source_files()
    readme = files["README.md"].read_text(encoding="utf-8")
    configs = {
        key: {"text": path.read_text(encoding="utf-8"), "data": yaml.safe_load(path.read_text(encoding="utf-8"))}
        for key, path in files.items()
        if key.endswith(".yaml")
    }
    info = {
        "name": "unlearning",
        "version": "0.1.0",
        "root": str(ROOT),
        "readme": readme,
        "blocks": [
            {"language": language, "code": text.rstrip()}
            for language, text in re.findall(r"```(\w+)\n(.*?)```", readme, re.S)
        ],
        "configs": configs,
        "methods": [asdict(METHODS.get(name)) for name in METHODS.names()],
        "losses": list(LOSSES.names()),
        "sources": sorted(files),
        "extensions": {
            path.stem.removeprefix("unlearning_"): path.read_text(encoding="utf-8")
            for path in EXAMPLES_ROOT.glob("unlearning_*.py")
        },
    }
    return {"unlearning": info}


class Handler(BaseHTTPRequestHandler):
    def send_content(self, body, content_type: str, status: int = 200) -> None:
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):  # noqa: N802
        parsed = urlsplit(self.path)
        try:
            if parsed.path == "/api/docs":
                self.send_content(json.dumps(build_catalog(), ensure_ascii=False), "application/json; charset=utf-8")
                return
            if parsed.path == "/api/source":
                params = parse_qs(parsed.query)
                path = source_files().get(params.get("file", [""])[0])
                if path is None:
                    raise ValueError("Unknown source")
                self.send_content(path.read_text(encoding="utf-8"), "text/plain; charset=utf-8")
                return
            if parsed.path == "/api/health":
                self.send_content('{"status":"ok"}', "application/json; charset=utf-8")
                return
            static_files = {
                "/": ("index.html", "text/html"),
                "/index.html": ("index.html", "text/html"),
                "/styles.css": ("styles.css", "text/css"),
                "/guide.css": ("guide.css", "text/css"),
            }
            filename, mime = static_files.get(parsed.path, (None, None))
            if filename is None:
                raise ValueError("Not found")
            self.send_content((STATIC_ROOT / filename).read_bytes(), mime + "; charset=utf-8")
        except (ValueError, FileNotFoundError, KeyError):
            self.send_content("Not found", "text/plain; charset=utf-8", 404)
        except Exception:
            self.send_content('{"error":"文档读取失败，请检查服务日志"}', "application/json; charset=utf-8", 500)

    def log_message(self, format, *args):
        return


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Unlearning Toolkit documentation server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8769)
    args = parser.parse_args(argv)
    build_catalog()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Unlearning Toolkit docs: http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
