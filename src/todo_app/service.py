"""All business logic for tasks and notes. API routes and MCP tools wrap these functions."""

from collections import defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from todo_app.models import Note, Task, utcnow

PRIORITIES = ("low", "medium", "high")
STRATEGIES = ("cascade", "detach")
_PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2, None: 3}

UNSET = object()


class NotFoundError(Exception):
    pass


class ValidationError(Exception):
    pass


class StrategyRequired(Exception):
    """The operation affects other tasks; caller must pick 'cascade' or 'detach'."""

    def __init__(self, message: str, *, open_descendants: int = 0, descendants: int = 0, notes: int = 0):
        super().__init__(message)
        self.open_descendants = open_descendants
        self.descendants = descendants
        self.notes = notes


def _validate_title(title: str) -> str:
    title = (title or "").strip()
    if not title:
        raise ValidationError("title must not be empty")
    return title


def _validate_priority(priority: str | None) -> str | None:
    if priority is not None and priority not in PRIORITIES:
        raise ValidationError(f"priority must be one of {PRIORITIES}")
    return priority


def _descendants(session: Session, task: Task) -> list[Task]:
    result = []
    stack = list(task.children)
    while stack:
        node = stack.pop()
        result.append(node)
        stack.extend(node.children)
    return result


# --- tasks ---

def create_task(
    session: Session,
    title: str,
    *,
    parent_id: int | None = None,
    description: str | None = None,
    priority: str | None = None,
    due_date: date | None = None,
) -> Task:
    title = _validate_title(title)
    _validate_priority(priority)
    if parent_id is not None:
        get_task(session, parent_id)
    task = Task(
        title=title, parent_id=parent_id, description=description,
        priority=priority, due_date=due_date,
    )
    session.add(task)
    session.commit()
    return task


def get_task(session: Session, task_id: int) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"task {task_id} not found")
    return task


def update_task(
    session: Session,
    task_id: int,
    *,
    title=UNSET,
    description=UNSET,
    priority=UNSET,
    due_date=UNSET,
    parent_id=UNSET,
) -> Task:
    task = get_task(session, task_id)
    if title is not UNSET:
        task.title = _validate_title(title)
    if description is not UNSET:
        task.description = description
    if priority is not UNSET:
        task.priority = _validate_priority(priority)
    if due_date is not UNSET:
        task.due_date = due_date
    if parent_id is not UNSET:
        if parent_id is not None:
            if parent_id == task.id:
                raise ValidationError("a task cannot be its own parent")
            new_parent = get_task(session, parent_id)
            ancestor = new_parent
            while ancestor is not None:
                if ancestor.id == task.id:
                    raise ValidationError("cannot move a task under its own descendant")
                ancestor = ancestor.parent
        task.parent_id = parent_id
    task.updated_at = utcnow()
    session.commit()
    return task


def complete_task(session: Session, task_id: int, strategy: str | None = None) -> Task:
    if strategy is not None and strategy not in STRATEGIES:
        raise ValidationError(f"strategy must be one of {STRATEGIES}")
    task = get_task(session, task_id)
    open_descendants = [d for d in _descendants(session, task) if d.status == "open"]
    if open_descendants:
        if strategy is None:
            raise StrategyRequired(
                f"task {task_id} has {len(open_descendants)} open subtask(s); "
                "choose strategy 'cascade' or 'detach'",
                open_descendants=len(open_descendants),
            )
        if strategy == "cascade":
            now = utcnow()
            for d in open_descendants:
                d.status = "done"
                d.completed_at = now
        else:  # detach: promote each child branch that still has open work
            for child in list(task.children):
                branch_open = child.status == "open" or any(
                    d.status == "open" for d in _descendants(session, child)
                )
                if branch_open:
                    child.parent_id = None
    task.status = "done"
    task.completed_at = utcnow()
    task.updated_at = utcnow()
    session.commit()
    return task


def reopen_task(session: Session, task_id: int) -> Task:
    task = get_task(session, task_id)
    task.status = "open"
    task.completed_at = None
    task.updated_at = utcnow()
    session.commit()
    return task


def delete_task(session: Session, task_id: int, strategy: str | None = None) -> None:
    if strategy is not None and strategy not in STRATEGIES:
        raise ValidationError(f"strategy must be one of {STRATEGIES}")
    task = get_task(session, task_id)
    if task.children:
        if strategy is None:
            descendants = _descendants(session, task)
            subtree_ids = [task.id] + [d.id for d in descendants]
            note_count = session.scalar(
                select(func.count()).select_from(Note).where(Note.task_id.in_(subtree_ids))
            )
            raise StrategyRequired(
                f"task {task_id} has {len(descendants)} subtask(s); "
                "choose strategy 'cascade' or 'detach'",
                descendants=len(descendants),
                notes=note_count,
            )
        if strategy == "detach":
            for child in list(task.children):
                child.parent_id = None
            session.flush()
    # the DB's ON DELETE CASCADE removes the subtree behind the ORM's back, so
    # evict those objects from the identity map or session.get keeps returning them
    doomed = _descendants(session, task)
    doomed_ids = {task.id} | {t.id for t in doomed}
    doomed_notes = [
        obj for obj in list(session.identity_map.values())
        if isinstance(obj, Note) and obj.task_id in doomed_ids
    ]
    session.delete(task)
    session.commit()
    for obj in doomed + doomed_notes:
        session.expunge(obj)


# --- notes ---

def add_note(session: Session, task_id: int, content: str) -> Note:
    content = (content or "").strip()
    if not content:
        raise ValidationError("note content must not be empty")
    get_task(session, task_id)
    note = Note(task_id=task_id, content=content)
    session.add(note)
    session.commit()
    return note


def _get_note(session: Session, note_id: int) -> Note:
    note = session.get(Note, note_id)
    if note is None:
        raise NotFoundError(f"note {note_id} not found")
    return note


def update_note(session: Session, note_id: int, content: str) -> Note:
    content = (content or "").strip()
    if not content:
        raise ValidationError("note content must not be empty")
    note = _get_note(session, note_id)
    note.content = content
    note.updated_at = utcnow()
    session.commit()
    return note


def delete_note(session: Session, note_id: int) -> None:
    note = _get_note(session, note_id)
    session.delete(note)
    session.commit()


# --- tree listing ---

def _order_key(task: Task):
    return (
        0 if task.status == "open" else 1,
        _PRIORITY_RANK.get(task.priority, 3),
        task.due_date is None,
        task.due_date or date.min,
        task.created_at,
        task.id,
    )


def _ancestor_ids(task: Task) -> set[int]:
    ids = set()
    node = task.parent
    while node is not None:
        ids.add(node.id)
        node = node.parent
    return ids


def list_tree(
    session: Session,
    *,
    include_completed: bool = True,
    query: str | None = None,
) -> list[dict]:
    tasks = session.scalars(select(Task)).all()
    note_counts = dict(
        session.execute(select(Note.task_id, func.count()).group_by(Note.task_id)).all()
    )

    visible = {t.id for t in tasks}
    if query:
        q = query.lower()
        matches = {
            t for t in tasks
            if q in t.title.lower() or (t.description and q in t.description.lower())
        }
        visible = {t.id for t in matches} | set().union(
            *(_ancestor_ids(t) for t in matches), set()
        )
    if not include_completed:
        open_tasks = [t for t in tasks if t.status == "open"]
        keep = {t.id for t in open_tasks} | set().union(
            *(_ancestor_ids(t) for t in open_tasks), set()
        )
        visible &= keep

    by_parent: dict[int | None, list[Task]] = defaultdict(list)
    for t in tasks:
        by_parent[t.parent_id].append(t)

    def build(parent_id: int | None) -> list[dict]:
        nodes = sorted(
            (t for t in by_parent.get(parent_id, []) if t.id in visible),
            key=_order_key,
        )
        return [
            {
                "id": t.id,
                "parent_id": t.parent_id,
                "title": t.title,
                "description": t.description,
                "status": t.status,
                "priority": t.priority,
                "due_date": t.due_date,
                "created_at": t.created_at,
                "updated_at": t.updated_at,
                "completed_at": t.completed_at,
                "note_count": note_counts.get(t.id, 0),
                "children": build(t.id),
            }
            for t in nodes
        ]

    return build(None)
