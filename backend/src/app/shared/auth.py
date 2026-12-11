from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app.shared.config import get_settings
from app.shared.telemetry import emit_audit_log


async def mcp_bearer_auth_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Protect /mcp with a static Bearer token when MCP_BEARER_TOKEN is configured."""
    token = get_settings().mcp_bearer_token
    if token and request.url.path.startswith("/mcp"):
        auth_header = request.headers.get("authorization", "")
        expected = f"Bearer {token}"
        if not hmac.compare_digest(auth_header, expected):
            emit_audit_log(
                "mcp.auth.failed",
                "failure",
                **{
                    "url.path": request.url.path,
                    "client.address": request.client.host if request.client else "unknown",
                },
            )
            return JSONResponse(status_code=401, content={"detail": "Unauthorized MCP token"})
    return await call_next(request)
