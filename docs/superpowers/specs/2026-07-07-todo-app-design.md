# Hierarchical Todo App — FastAPI + FastMCP + Vanilla Frontend

## Context

Brandon wants a persistent personal task tracker in the empty repo `/home/brandon/Projects/course/todo-list`, usable two ways: a browser frontend and an MCP server so agents can manage tasks. Tasks form a tree (arbitrary nesting), each task carries a log of notes. The design below was refined through four rounds of Q&A and every decision is user-confirmed.

**Confirmed decisions:**
- **Storage:** SQLite (WAL mode) — chosen over markdown/"open knowledge" files because frontend + MCP agent are concurrent writers. Schema designed so a one-way markdown export can be added later.
- **Hierarchy:** arbitrary nesting (any task can have subtasks).
- **Notes:** multiple notes per task, each its own record with timestamps (comment-thread style).
- **Completion:** completing a task with open descendants requires a `strategy` — `cascade` (mark whole branch done) or `detach` (promote open child subtrees to top level, then complete). Reopen affects only that task.
- **Deletion:** same choice pattern — `cascade` (delete subtree + notes) or `detach` (promote children to top level, delete just this task).
- **Task fields:** title, description, status, priority (low/med/high), due date, timestamps.
- **Ordering:** fixed smart order — open before done → priority desc (high>med>low>none) → due date asc (nulls last) → created asc. No manual reorder.
- **Frontend:** vanilla HTML/CSS/JS served by FastAPI, no build step. Outline-tree view (Workflowy-style) with collapsible nodes, checkboxes, and a detail panel (fields + notes log). Basic filter: title/description text match + hide-completed toggle.
- **MCP:** FastMCP mounted on the same FastAPI app over HTTP at `/mcp` — one process, shared service layer.
- **Auth:** single shared secret. Middleware checks `Authorization: Bearer <token>` on `/api/*` and `/mcp`; token from env var `TODO_API_TOKEN`. Frontend prompts once, stores in localStorage. Static files served open.
- **Tooling:** uv. Tests with pytest.

## Architecture

One Python package; the **service layer owns all business logic**, and both the REST API and MCP tools are thin wrappers over it:

```
todo-list/
├── CLAUDE.md
├── pyproject.toml            # uv-managed; deps: fastapi, fastmcp, sqlalchemy, uvicorn; dev: pytest, httpx
├── .env.example              # TODO_API_TOKEN=changeme, TODO_DB_PATH=./todo.db
├── docs/superpowers/specs/2026-07-07-todo-app-design.md   # spec doc (content = this design)
├── src/todo_app/
│   ├── config.py             # settings from env (db path, token)
│   ├── db.py                 # SQLAlchemy engine/session; enable WAL + foreign_keys pragma
│   ├── models.py             # Task, Note ORM models
│   ├── schemas.py            # Pydantic request/response models
│   ├── service.py            # ALL business logic (tree ops, strategies, smart order, cycle checks)
│   ├── auth.py               # bearer-token middleware for /api and /mcp
│   ├── api.py                # FastAPI router (/api/*)
│   ├── mcp_server.py         # FastMCP tools wrapping service.py
│   ├── app.py                # assembles: FastAPI + auth middleware + router + MCP mount + static
│   └── static/               # index.html, style.css, app.js
└── tests/
    ├── conftest.py           # tmp SQLite per test
    ├── test_service.py       # tree logic: cascade/detach complete+delete, cycle prevention, smart order
    ├── test_api.py           # endpoints + auth (401 without token) via httpx TestClient
    └── test_mcp.py           # tools via fastmcp in-memory Client
```

## Data model (SQLite)

```sql
tasks:
  id INTEGER PK
  parent_id INTEGER NULL REFERENCES tasks(id)   -- NULL = top-level
  title TEXT NOT NULL
  description TEXT NULL
  status TEXT NOT NULL DEFAULT 'open'           -- 'open' | 'done'
  priority TEXT NULL                            -- 'low' | 'medium' | 'high'
  due_date DATE NULL
  created_at / updated_at / completed_at TIMESTAMP

notes:
  id INTEGER PK
  task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE
  content TEXT NOT NULL
  created_at / updated_at TIMESTAMP
```

## Service layer semantics (the tricky bits)

- **complete_task(id, strategy=None):** if no open descendants → complete directly. If open descendants exist and strategy is None → raise `StrategyRequired` (carries open-descendant count; API maps it to HTTP 409 so the UI shows the cascade/detach dialog). `cascade` → mark all open descendants done. `detach` → each immediate child subtree containing any open task gets `parent_id=NULL` (promoted to top level); fully-done child subtrees stay; then complete the task.
- **delete_task(id, strategy=None):** no children → delete. With children and no strategy → `StrategyRequired` (with subtask/note counts for the confirm dialog). `cascade` → delete subtree (notes go via FK cascade). `detach` → set children's `parent_id=NULL`, delete the task.
- **update_task re-parenting:** setting `parent_id` must reject self/descendant targets (cycle check by walking ancestors).
- **Smart order** applied to siblings at every level in `list_tree` and search results.

## REST API (`/api`, bearer-protected)

- `GET /api/tasks?query=&include_completed=` → full tree (nested JSON, smart-ordered)
- `POST /api/tasks` · `GET/PATCH /api/tasks/{id}` · `DELETE /api/tasks/{id}?strategy=`
- `POST /api/tasks/{id}/complete` (body: optional strategy) · `POST /api/tasks/{id}/reopen`
- `POST /api/tasks/{id}/notes` · `PATCH /api/notes/{id}` · `DELETE /api/notes/{id}`
- Missing-strategy conflicts → 409 with counts; UI dialogs retry with chosen strategy.

## MCP tools (`/mcp`, same bearer token)

`list_tasks(query, include_completed)`, `get_task`, `create_task`, `update_task`, `complete_task(task_id, strategy)`, `reopen_task`, `delete_task(task_id, strategy)`, `add_note`, `update_note`, `delete_note`. Mounted via FastMCP's ASGI `http_app()` into the FastAPI app (shared lifespan). Docstrings explain the cascade/detach strategies so agents pick sensibly.

Agent connection: `claude mcp add --transport http todo http://localhost:8000/mcp --header "Authorization: Bearer <token>"`.

## Frontend (vanilla, `static/`)

- Outline tree: indent per depth, ▶/▼ collapse toggles (state in localStorage), checkbox = complete/reopen, priority badge + due date inline; done tasks struck through.
- Detail panel on click: editable title/description/priority/due date, notes log with add/edit/delete.
- Toolbar: "New task", filter text box, hide-completed toggle.
- Dialogs: cascade/detach chooser on 409; delete confirm with counts.
- First load: prompt for API token → localStorage; on 401 re-prompt.
- Re-render tree from `GET /api/tasks` after each mutation (simple, fine at personal scale).

## Implementation order

1. **Scaffold:** `git init`, uv project (`pyproject.toml`, `src/` layout), `.env.example`, CLAUDE.md, spec doc committed.
2. **Core (TDD):** `models.py`, `db.py`, `service.py` + `test_service.py` — this is where cascade/detach, cycle checks, smart order live.
3. **API (TDD):** `auth.py`, `api.py`, `app.py` + `test_api.py`.
4. **MCP (TDD):** `mcp_server.py` + `test_mcp.py` (fastmcp in-memory client).
5. **Frontend:** `static/` files; verify in browser via chrome-devtools MCP.
6. **End-to-end verification** (below), then final commit.

## CLAUDE.md content (created in step 1)

Commands: `uv sync`; run: `uv run uvicorn todo_app.app:app --reload`; tests: `uv run pytest`, single test: `uv run pytest tests/test_service.py::test_name -x`. Architecture note: service.py is the single source of business logic — API routes and MCP tools must stay thin wrappers; auth middleware covers /api and /mcp; frontend is buildless vanilla JS.

## Verification

1. `uv run pytest` — all green.
2. Start server with `TODO_API_TOKEN=test`; `curl` without token → 401; with token → create a goal, nested subtasks, notes; complete parent without strategy → 409; retry with `detach` → children promoted (verify via GET tree).
3. Open `http://localhost:8000` with chrome-devtools MCP: enter token, build a small tree, exercise complete/delete dialogs, filter box, notes CRUD.
4. `claude mcp add --transport http todo ... --header` then exercise `list_tasks`/`create_task`/`complete_task` through MCP to confirm agent path works.
