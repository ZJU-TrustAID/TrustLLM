"""Same-origin reverse proxy for chapter frontend servers.

All chapter frontends are reached through ``/proxy/{toolkit}/...`` so the hub
occupies a single browser-facing port; the chapter servers keep listening on
loopback ports that never reach the user. The proxy:

- forwards method, query, headers and body to ``127.0.0.1:{port}``;
- rewrites ``frame-ancestors 'none'`` to ``'self'`` in CSP headers (the embedded
  page is same-origin with the hub, so no host-specific exception is needed);
- returns a friendly 503 page when the chapter server is not running yet, and a
  distinct 504 when the chapter answers too slowly.
"""
from __future__ import annotations

from typing import Any

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

_HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
}
_MAX_BODY_BYTES = 64 * 1024 * 1024
# 章节接口里有分钟级的同步调用（模型冷加载 + 推理），读超时与各章 chapter.yaml 的
# timeout: 3600 对齐；连接超时保持短，服务未启动时快速失败。
_UPSTREAM_TIMEOUT = httpx.Timeout(3600.0, connect=10.0)


class ProxyGateway:
    """Forwards requests to chapter frontend servers on loopback ports."""

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(timeout=_UPSTREAM_TIMEOUT)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def forward(self, request: Request, port: int, path: str) -> Response:
        target_path = "/" + path
        url = httpx.URL(f"http://127.0.0.1:{port}{target_path}")
        if request.url.query:
            url = url.copy_merge_params(request.query_params)
        headers = {
            name: value
            for name, value in request.headers.items()
            if name.lower() not in _HOP_BY_HOP and name.lower() != "host"
        }
        # The Hub already validated the browser origin for this route.
        if path == "api/update":
            headers["origin"] = f"http://127.0.0.1:{port}"
        body = await request.body()
        try:
            upstream = await self._client.send(
                self._client.build_request(request.method, url, headers=headers, content=body),
                stream=True, follow_redirects=False,
            )
        except httpx.TimeoutException:
            return _timeout_page(path)
        except httpx.TransportError:
            return _unavailable_page(path)

        response_headers = {
            name: value
            for name, value in upstream.headers.items()
            if name.lower() not in _HOP_BY_HOP and name.lower() != "content-length"
        }
        if "content-security-policy" in response_headers:
            response_headers["content-security-policy"] = response_headers[
                "content-security-policy"
            ].replace("frame-ancestors 'none'", "frame-ancestors 'self'")

        async def _relay():
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:
                await upstream.aclose()

        return StreamingResponse(
            _relay(),
            status_code=upstream.status_code,
            headers=response_headers,
            media_type=upstream.headers.get("content-type"),
        )


_ERROR_PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<style>body{font:14px/1.7 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0;color:#67718a;background:#fafbfc}
.box{text-align:center}.box h2{color:#1c2330;font-size:16px}</style></head>
<body><div class="box"><h2>%(title)s</h2>
<p>%(hint)s</p></div></body></html>"""


def _gateway_error_page(path: str, *, status: int, error: str, title: str, hint: str) -> Response:
    if path.startswith("api/") or path == "api":
        return JSONResponse(status_code=status, content={"error": error, "message": title})
    return HTMLResponse(_ERROR_PAGE % {"title": title, "hint": hint}, status_code=status)


def _unavailable_page(path: str) -> Response:
    return _gateway_error_page(
        path, status=503, error="chapter-server-not-running", title="该章交互服务尚未启动",
        hint="请在工具栏的「启动」按钮处启动该章自带前端。",
    )


def _timeout_page(path: str) -> Response:
    return _gateway_error_page(
        path, status=504, error="chapter-server-timeout", title="该章交互服务响应超时",
        hint="任务可能仍在后台运行；请稍后刷新页面查看结果。",
    )


def proxy_unavailable_data() -> dict[str, Any]:
    return {"error": "chapter-server-not-running"}


__all__ = ["ProxyGateway"]
