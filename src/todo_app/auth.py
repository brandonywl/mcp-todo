import secrets

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

PROTECTED_PREFIXES = ("/api", "/mcp")


class BearerAuthMiddleware:
    """Pure ASGI middleware (not BaseHTTPMiddleware) so streaming MCP responses pass through."""

    def __init__(self, app: ASGIApp, token: str):
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith(PROTECTED_PREFIXES):
            auth = ""
            for name, value in scope["headers"]:
                if name == b"authorization":
                    auth = value.decode("latin-1")
                    break
            expected = f"Bearer {self.token}"
            if not (auth and secrets.compare_digest(auth, expected)):
                response = JSONResponse({"detail": "invalid or missing bearer token"}, status_code=401)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
