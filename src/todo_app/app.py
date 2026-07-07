from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from todo_app import service
from todo_app.api import router
from todo_app.auth import BearerAuthMiddleware
from todo_app.config import load_settings
from todo_app.db import create_session_factory

STATIC_DIR = Path(__file__).parent / "static"


def create_app(*, db_path: str | Path, api_token: str) -> FastAPI:
    app = FastAPI(title="Todo App")
    app.state.session_factory = create_session_factory(db_path)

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
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    app.add_middleware(BearerAuthMiddleware, token=api_token)
    return app


def __getattr__(name: str):
    # lazy default app so `uvicorn todo_app.app:app` works without import side effects
    if name == "app":
        settings = load_settings()
        return create_app(db_path=settings.db_path, api_token=settings.api_token)
    raise AttributeError(name)
