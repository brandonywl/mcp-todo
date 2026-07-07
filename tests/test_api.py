import pytest
from fastapi.testclient import TestClient

from todo_app.app import create_app

TOKEN = "test-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=tmp_path / "api.db", api_token=TOKEN)
    with TestClient(app) as c:
        yield c


def create(client, title, **kwargs):
    resp = client.post("/api/tasks", json={"title": title, **kwargs}, headers=AUTH)
    assert resp.status_code == 201, resp.text
    return resp.json()


# --- auth ---

def test_api_requires_token(client):
    assert client.get("/api/tasks").status_code == 401
    bad = {"Authorization": "Bearer wrong"}
    assert client.get("/api/tasks", headers=bad).status_code == 401


def test_static_root_not_protected(client):
    assert client.get("/").status_code != 401


def test_mcp_mounted_and_protected(client):
    assert client.post("/mcp").status_code == 401
    # with the token the MCP endpoint itself responds (a protocol-level error is fine,
    # but 404/405 would mean nothing is mounted there)
    assert client.post("/mcp", headers=AUTH).status_code not in (401, 404, 405)


# --- task CRUD ---

def test_create_and_get_task(client):
    task = create(client, "Buy milk", priority="high", due_date="2026-08-01",
                  description="2 liters")
    assert task["status"] == "open"
    got = client.get(f"/api/tasks/{task['id']}", headers=AUTH).json()
    assert got["title"] == "Buy milk"
    assert got["priority"] == "high"
    assert got["due_date"] == "2026-08-01"
    assert got["notes"] == []


def test_create_task_empty_title_rejected(client):
    resp = client.post("/api/tasks", json={"title": "  "}, headers=AUTH)
    assert resp.status_code == 400


def test_get_missing_task_404(client):
    assert client.get("/api/tasks/999", headers=AUTH).status_code == 404


def test_patch_updates_only_sent_fields(client):
    task = create(client, "t", priority="high")
    resp = client.patch(f"/api/tasks/{task['id']}", json={"title": "renamed"}, headers=AUTH)
    assert resp.status_code == 200
    body = resp.json()
    assert body["title"] == "renamed"
    assert body["priority"] == "high"  # untouched


def test_patch_null_clears_field(client):
    task = create(client, "t", priority="high")
    body = client.patch(f"/api/tasks/{task['id']}", json={"priority": None}, headers=AUTH).json()
    assert body["priority"] is None


def test_patch_reparent_cycle_rejected(client):
    a = create(client, "a")
    b = create(client, "b", parent_id=a["id"])
    resp = client.patch(f"/api/tasks/{a['id']}", json={"parent_id": b["id"]}, headers=AUTH)
    assert resp.status_code == 400


# --- tree ---

def test_tree_nesting_and_filters(client):
    goal = create(client, "goal")
    sub = create(client, "needle sub", parent_id=goal["id"])
    create(client, "other")

    tree = client.get("/api/tasks", headers=AUTH).json()
    goal_node = next(t for t in tree if t["id"] == goal["id"])
    assert [c["id"] for c in goal_node["children"]] == [sub["id"]]

    filtered = client.get("/api/tasks", params={"query": "needle"}, headers=AUTH).json()
    assert [t["id"] for t in filtered] == [goal["id"]]

    client.post(f"/api/tasks/{sub['id']}/complete", headers=AUTH)
    client.post(f"/api/tasks/{goal['id']}/complete", headers=AUTH)
    open_only = client.get("/api/tasks", params={"include_completed": "false"}, headers=AUTH).json()
    assert [t["id"] for t in open_only] == [next(
        t["id"] for t in tree if t["title"] == "other"
    )]


# --- complete / reopen ---

def test_complete_requires_strategy_conflict(client):
    goal = create(client, "goal")
    child = create(client, "child", parent_id=goal["id"])
    resp = client.post(f"/api/tasks/{goal['id']}/complete", headers=AUTH)
    assert resp.status_code == 409
    assert resp.json()["detail"]["open_descendants"] == 1

    resp = client.post(f"/api/tasks/{goal['id']}/complete",
                       json={"strategy": "detach"}, headers=AUTH)
    assert resp.status_code == 200
    assert resp.json()["status"] == "done"
    promoted = client.get(f"/api/tasks/{child['id']}", headers=AUTH).json()
    assert promoted["parent_id"] is None


def test_reopen(client):
    task = create(client, "t")
    client.post(f"/api/tasks/{task['id']}/complete", headers=AUTH)
    resp = client.post(f"/api/tasks/{task['id']}/reopen", headers=AUTH)
    assert resp.status_code == 200
    assert resp.json()["status"] == "open"


# --- delete ---

def test_delete_requires_strategy_conflict(client):
    goal = create(client, "goal")
    create(client, "child", parent_id=goal["id"])
    resp = client.delete(f"/api/tasks/{goal['id']}", headers=AUTH)
    assert resp.status_code == 409
    assert resp.json()["detail"]["descendants"] == 1

    resp = client.delete(f"/api/tasks/{goal['id']}", params={"strategy": "cascade"}, headers=AUTH)
    assert resp.status_code == 204
    assert client.get(f"/api/tasks/{goal['id']}", headers=AUTH).status_code == 404


# --- notes ---

def test_note_crud(client):
    task = create(client, "t")
    resp = client.post(f"/api/tasks/{task['id']}/notes", json={"content": "hello"}, headers=AUTH)
    assert resp.status_code == 201
    note = resp.json()
    assert note["content"] == "hello"

    updated = client.patch(f"/api/notes/{note['id']}", json={"content": "v2"}, headers=AUTH)
    assert updated.status_code == 200
    assert updated.json()["content"] == "v2"

    assert client.delete(f"/api/notes/{note['id']}", headers=AUTH).status_code == 204
    assert client.patch(f"/api/notes/{note['id']}", json={"content": "x"},
                        headers=AUTH).status_code == 404


def test_note_on_missing_task_404(client):
    resp = client.post("/api/tasks/999/notes", json={"content": "n"}, headers=AUTH)
    assert resp.status_code == 404
