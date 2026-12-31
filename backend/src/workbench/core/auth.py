"""Optional bearer-token auth for the control plane.

Disabled when WORKBENCH_AUTH_TOKEN is empty (local single-user default).
SSE endpoints cannot set headers via EventSource, so a `token` query parameter
is accepted as an alternative for GET requests.
"""

import hmac

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

PUBLIC_PATHS = {"/api/health", "/", "/docs", "/openapi.json", "/redoc"}


class AuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, token: str, api_prefix: str = "/api") -> None:
        super().__init__(app)
        self._token = token
        self._api_prefix = api_prefix

    async def dispatch(self, request: Request, call_next):
        if not self._token:
            return await call_next(request)
        path = request.url.path
        if path in PUBLIC_PATHS or not path.startswith(self._api_prefix):
            return await call_next(request)
        provided = ""
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            provided = header[7:].strip()
        if not provided:
            provided = request.query_params.get("token", "")
        if not hmac.compare_digest(provided, self._token):
            return JSONResponse(
                status_code=401,
                content={"error": {"code": "unauthorized",
                                   "message": "缺少或错误的访问令牌。", "details": {}}},
            )
        return await call_next(request)