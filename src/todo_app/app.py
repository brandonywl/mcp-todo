from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from todo_app import service
from todo_app.api import router
from todo_app.auth import BearerAuthMiddleware
from todo_app.config import load_settings
from todo_app.db import create_session_factory
from todo_app.mcp_server import create_mcp

STATIC_DIR = Path(__file__).parent / "static"


class _McpPathNormalizer:
    """Treat '/mcp' exactly like '/mcp/' so clients configured either way connect."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/mcp":
            scope = dict(scope, path="/mcp/", raw_path=b"/mcp/")
        await self.app(scope, receive, send)


def create_app(*, db_path: str | Path, api_token: str) -> FastAPI:
    session_factory = create_session_factory(db_path)
    mcp_app = create_mcp(session_factory).http_app(path="/")
    # the MCP lifespan must be passed to FastAPI or its session manager never starts
    app = FastAPI(title="Todo App", lifespan=mcp_app.lifespan)
    app.state.session_factory = session_factory

    @app.exception_handler(service.NotFoundError)
    def not_found(_request: Request, exc: service.NotFoundError):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(service.ValidationError)
    def invalid(_request: Request, exc: service.ValidationError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(service.StrategyRequired)
    def strategy_required(_request: Request, exc: service.StrategyRequired):
        return JSONResponse(
            {
                "detail": {
                    "message": str(exc),
                    "open_descendants": exc.open_descendants,
                    "descendants": exc.descendants,
                    "notes": exc.notes,
                }
            },
            status_code=409,
        )

    app.include_router(router)
    app.mount("/mcp", mcp_app)
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    app.add_middleware(_McpPathNormalizer)
    app.add_middleware(BearerAuthMiddleware, token=api_token)
    return app


def __getattr__(name: str):
    # lazy default app so `uvicorn todo_app.app:app` works without import side effects
    if name == "app":
        settings = load_settings()
        return create_app(db_path=settings.db_path, api_token=settings.api_token)
    raise AttributeError(name)
