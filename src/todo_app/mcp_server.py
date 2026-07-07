"""FastMCP tools for agents. Thin wrappers over the service layer, like the REST routes."""

from datetime import date

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from sqlalchemy.orm import sessionmaker

from todo_app import service
from todo_app.schemas import NoteOut, TaskDetailOut, TaskOut, TreeNodeOut

STRATEGY_DOC = (
    "If the task still has open subtasks you must pass strategy: "
    "'cascade' applies the operation to the whole subtree; 'detach' first promotes "
    "the child branches to top-level tasks so they live on independently."
)

CLEARABLE_FIELDS = ("description", "priority", "due_date", "parent_id")


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ToolError(f"due_date must be YYYY-MM-DD: {exc}") from exc


def _task(task) -> dict:
    return TaskOut.model_validate(task).model_dump(mode="json")


def _detail(task) -> dict:
    return TaskDetailOut.model_validate(task).model_dump(mode="json")


def _note(note) -> dict:
    return NoteOut.model_validate(note).model_dump(mode="json")


def create_mcp(session_factory: sessionmaker) -> FastMCP:
    mcp = FastMCP("todo")

    def run(fn):
        """Run a service call in a fresh session, surfacing domain errors to the agent."""
        with session_factory() as session:
            try:
                return fn(session)
            except (service.NotFoundError, service.ValidationError, service.StrategyRequired) as exc:
                raise ToolError(str(exc)) from exc

    @mcp.tool
    def list_tasks(query: str | None = None, include_completed: bool = True) -> list[dict]:
        """List all tasks as a nested tree (children inside parents), sorted with open
        tasks first, then by priority, due date, and creation time. Optionally filter
        by a text query matched against title/description (ancestors of matches are kept)."""
        nodes = run(lambda s: service.list_tree(s, include_completed=include_completed, query=query))
        return [TreeNodeOut.model_validate(n).model_dump(mode="json") for n in nodes]

    @mcp.tool
    def get_task(task_id: int) -> dict:
        """Get one task with all its fields and its full list of notes."""
        return run(lambda s: _detail(service.get_task(s, task_id)))

    @mcp.tool
    def create_task(
        title: str,
        parent_id: int | None = None,
        description: str | None = None,
        priority: str | None = None,
        due_date: str | None = None,
    ) -> dict:
        """Create a task. Pass parent_id to create it as a subtask of another task.
        priority is 'low', 'medium' or 'high'; due_date is YYYY-MM-DD."""
        parsed = _parse_date(due_date)
        return run(lambda s: _task(service.create_task(
            s, title, parent_id=parent_id, description=description,
            priority=priority, due_date=parsed,
        )))

    @mcp.tool
    def update_task(
        task_id: int,
        title: str | None = None,
        description: str | None = None,
        priority: str | None = None,
        due_date: str | None = None,
        parent_id: int | None = None,
        clear_fields: list[str] | None = None,
    ) -> dict:
        """Edit a task. Only the arguments you pass are changed. To empty a field
        (or move a task to top level), list it in clear_fields instead — one of
        'description', 'priority', 'due_date', 'parent_id'. Changing parent_id
        re-parents the task; moving a task under its own descendant is rejected."""
        fields = {}
        if title is not None:
            fields["title"] = title
        if description is not None:
            fields["description"] = description
        if priority is not None:
            fields["priority"] = priority
        if due_date is not None:
            fields["due_date"] = _parse_date(due_date)
        if parent_id is not None:
            fields["parent_id"] = parent_id
        for name in clear_fields or []:
            if name not in CLEARABLE_FIELDS:
                raise ToolError(f"clear_fields entries must be one of {CLEARABLE_FIELDS}")
            fields[name] = None
        return run(lambda s: _task(service.update_task(s, task_id, **fields)))

    @mcp.tool(description="Mark a task as done. " + STRATEGY_DOC)
    def complete_task(task_id: int, strategy: str | None = None) -> dict:
        return run(lambda s: _task(service.complete_task(s, task_id, strategy)))

    @mcp.tool
    def reopen_task(task_id: int) -> dict:
        """Set a completed task back to open. Subtasks keep their own statuses."""
        return run(lambda s: _task(service.reopen_task(s, task_id)))

    @mcp.tool(description="Delete a task and its notes permanently. " + STRATEGY_DOC)
    def delete_task(task_id: int, strategy: str | None = None) -> dict:
        run(lambda s: service.delete_task(s, task_id, strategy))
        return {"deleted": task_id}

    @mcp.tool
    def add_note(task_id: int, content: str) -> dict:
        """Attach a note to a task. Notes are a timestamped log of progress/context."""
        return run(lambda s: _note(service.add_note(s, task_id, content)))

    @mcp.tool
    def update_note(note_id: int, content: str) -> dict:
        """Replace the text of an existing note."""
        return run(lambda s: _note(service.update_note(s, note_id, content)))

    @mcp.tool
    def delete_note(note_id: int) -> dict:
        """Delete a note permanently."""
        run(lambda s: service.delete_note(s, note_id))
        return {"deleted": note_id}

    return mcp
