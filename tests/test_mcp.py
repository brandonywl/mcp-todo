import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from todo_app.db import create_session_factory
from todo_app.mcp_server import create_mcp


@pytest.fixture
def mcp(tmp_path):
    return create_mcp(create_session_factory(tmp_path / "mcp.db"))


async def call(client, tool, **args):
    return (await client.call_tool(tool, args)).data


async def test_create_get_and_list(mcp):
    async with Client(mcp) as client:
        goal = await call(client, "create_task", title="goal", priority="high",
                          due_date="2026-08-01")
        assert goal["status"] == "open"
        assert goal["due_date"] == "2026-08-01"

        sub = await call(client, "create_task", title="sub", parent_id=goal["id"])
        await call(client, "add_note", task_id=sub["id"], content="a note")

        detail = await call(client, "get_task", task_id=sub["id"])
        assert detail["notes"][0]["content"] == "a note"

        tree = await call(client, "list_tasks")
        assert tree[0]["id"] == goal["id"]
        assert tree[0]["children"][0]["id"] == sub["id"]


async def test_update_and_clear_fields(mcp):
    async with Client(mcp) as client:
        goal = await call(client, "create_task", title="goal")
        sub = await call(client, "create_task", title="sub", parent_id=goal["id"],
                         priority="low")
        updated = await call(client, "update_task", task_id=sub["id"], title="renamed")
        assert updated["title"] == "renamed"
        assert updated["priority"] == "low"  # untouched

        cleared = await call(client, "update_task", task_id=sub["id"],
                             clear_fields=["priority", "parent_id"])
        assert cleared["priority"] is None
        assert cleared["parent_id"] is None  # promoted to top level


async def test_complete_requires_strategy_then_detach(mcp):
    async with Client(mcp) as client:
        goal = await call(client, "create_task", title="goal")
        sub = await call(client, "create_task", title="sub", parent_id=goal["id"])

        with pytest.raises(ToolError, match="cascade"):
            await call(client, "complete_task", task_id=goal["id"])

        done = await call(client, "complete_task", task_id=goal["id"], strategy="detach")
        assert done["status"] == "done"
        promoted = await call(client, "get_task", task_id=sub["id"])
        assert promoted["parent_id"] is None

        reopened = await call(client, "reopen_task", task_id=goal["id"])
        assert reopened["status"] == "open"


async def test_delete_and_note_crud(mcp):
    async with Client(mcp) as client:
        goal = await call(client, "create_task", title="goal")
        await call(client, "create_task", title="sub", parent_id=goal["id"])

        with pytest.raises(ToolError, match="strategy"):
            await call(client, "delete_task", task_id=goal["id"])
        await call(client, "delete_task", task_id=goal["id"], strategy="cascade")
        tree = await call(client, "list_tasks")
        assert tree == []

        task = await call(client, "create_task", title="t")
        note = await call(client, "add_note", task_id=task["id"], content="v1")
        updated = await call(client, "update_note", note_id=note["id"], content="v2")
        assert updated["content"] == "v2"
        await call(client, "delete_note", note_id=note["id"])
        detail = await call(client, "get_task", task_id=task["id"])
        assert detail["notes"] == []


async def test_missing_task_is_tool_error(mcp):
    async with Client(mcp) as client:
        with pytest.raises(ToolError, match="not found"):
            await call(client, "get_task", task_id=999)
