# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

- Install dependencies: `uv sync`
- Run the server: `TODO_API_TOKEN=<secret> uv run uvicorn todo_app.app:app --reload` (serves frontend at http://localhost:8000, API at `/api`, MCP at `/mcp`)
- Run all tests: `uv run pytest`
- Run a single test: `uv run pytest tests/test_service.py::test_name -x`

## Architecture

Personal hierarchical todo tracker. One process serves three surfaces, all backed by the same SQLite database (WAL mode):

- **`src/todo_app/service.py` is the single source of business logic.** REST routes (`api.py`) and MCP tools (`mcp_server.py`) must stay thin wrappers over it — never put tree logic, status transitions, or validation in the route/tool layer.
- `app.py` assembles everything: FastAPI app + bearer-auth middleware + `/api` router + FastMCP mounted at `/mcp` (via `http_app()`, sharing lifespan) + static frontend from `static/`.
- Frontend is buildless vanilla HTML/CSS/JS in `src/todo_app/static/` — no toolchain, edit and reload.

### Domain rules that shape the code

- Tasks form a tree of arbitrary depth via `tasks.parent_id`. Re-parenting must reject self/descendant targets (cycle check in service layer).
- Completing or deleting a task that has open descendants/children requires a `strategy`: `cascade` (apply to whole subtree) or `detach` (promote children to top level first). Without one, the service raises `StrategyRequired`, which the API maps to HTTP 409 with counts — the frontend turns that into a chooser dialog, and MCP tools expose it as a parameter.
- Sibling ordering is fixed "smart order" everywhere: open before done → priority (high>medium>low>none) → due date asc (nulls last) → created asc. There is no manual ordering.
- Notes are independent records attached to tasks (not a text blob); they cascade-delete with their task.

### Auth

Single shared secret from `TODO_API_TOKEN` env var, checked by middleware on `/api/*` and `/mcp` (`Authorization: Bearer <token>`). Static files are unauthenticated; the frontend prompts for the token once and keeps it in localStorage.

### Tests

pytest with a temp SQLite file per test (see `tests/conftest.py`). API tests use httpx/TestClient against the assembled app; MCP tests use the fastmcp in-memory client. When adding behavior, add it to the service layer with a service test first — API/MCP tests only need to cover the wrapping.

## Design doc

The full validated design (decision history included) lives at `docs/superpowers/specs/2026-07-07-todo-app-design.md`.
