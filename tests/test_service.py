from datetime import date

import pytest

from todo_app import service
from todo_app.service import NotFoundError, StrategyRequired, ValidationError


def make_tree(session):
    """goal > (sub_open > leaf_open, sub_done) — a parent with one open and one done branch."""
    goal = service.create_task(session, "goal")
    sub_open = service.create_task(session, "sub open", parent_id=goal.id)
    leaf_open = service.create_task(session, "leaf open", parent_id=sub_open.id)
    sub_done = service.create_task(session, "sub done", parent_id=goal.id)
    service.complete_task(session, sub_done.id)
    return goal, sub_open, leaf_open, sub_done


# --- create ---

def test_create_task_defaults(session):
    task = service.create_task(session, "Buy milk")
    assert task.id is not None
    assert task.title == "Buy milk"
    assert task.status == "open"
    assert task.parent_id is None
    assert task.description is None
    assert task.priority is None
    assert task.due_date is None
    assert task.created_at is not None
    assert task.completed_at is None


def test_create_task_with_fields_and_parent(session):
    parent = service.create_task(session, "parent")
    task = service.create_task(
        session, "child", parent_id=parent.id,
        description="details", priority="high", due_date=date(2026, 8, 1),
    )
    assert task.parent_id == parent.id
    assert task.description == "details"
    assert task.priority == "high"
    assert task.due_date == date(2026, 8, 1)


def test_create_task_missing_parent(session):
    with pytest.raises(NotFoundError):
        service.create_task(session, "orphan", parent_id=999)


def test_create_task_empty_title(session):
    with pytest.raises(ValidationError):
        service.create_task(session, "   ")


def test_create_task_bad_priority(session):
    with pytest.raises(ValidationError):
        service.create_task(session, "t", priority="urgent")


# --- get / update ---

def test_get_task_not_found(session):
    with pytest.raises(NotFoundError):
        service.get_task(session, 42)


def test_update_task_fields(session):
    task = service.create_task(session, "old")
    updated = service.update_task(
        session, task.id, title="new", description="d",
        priority="low", due_date=date(2026, 9, 1),
    )
    assert updated.title == "new"
    assert updated.description == "d"
    assert updated.priority == "low"
    assert updated.due_date == date(2026, 9, 1)


def test_update_task_clear_field(session):
    task = service.create_task(session, "t", priority="high")
    updated = service.update_task(session, task.id, priority=None)
    assert updated.priority is None


def test_reparent_task(session):
    a = service.create_task(session, "a")
    b = service.create_task(session, "b")
    moved = service.update_task(session, b.id, parent_id=a.id)
    assert moved.parent_id == a.id
    top = service.update_task(session, b.id, parent_id=None)
    assert top.parent_id is None


def test_reparent_to_self_rejected(session):
    a = service.create_task(session, "a")
    with pytest.raises(ValidationError):
        service.update_task(session, a.id, parent_id=a.id)


def test_reparent_to_descendant_rejected(session):
    a = service.create_task(session, "a")
    b = service.create_task(session, "b", parent_id=a.id)
    c = service.create_task(session, "c", parent_id=b.id)
    with pytest.raises(ValidationError):
        service.update_task(session, a.id, parent_id=c.id)


# --- complete / reopen ---

def test_complete_leaf(session):
    task = service.create_task(session, "t")
    done = service.complete_task(session, task.id)
    assert done.status == "done"
    assert done.completed_at is not None


def test_complete_parent_with_all_children_done(session):
    parent = service.create_task(session, "p")
    child = service.create_task(session, "c", parent_id=parent.id)
    service.complete_task(session, child.id)
    done = service.complete_task(session, parent.id)  # no strategy needed
    assert done.status == "done"


def test_complete_with_open_descendants_requires_strategy(session):
    goal, *_ = make_tree(session)
    with pytest.raises(StrategyRequired) as exc:
        service.complete_task(session, goal.id)
    assert exc.value.open_descendants == 2  # sub_open + leaf_open


def test_complete_cascade(session):
    goal, sub_open, leaf_open, sub_done = make_tree(session)
    service.complete_task(session, goal.id, strategy="cascade")
    for t in (goal, sub_open, leaf_open):
        assert service.get_task(session, t.id).status == "done"


def test_complete_detach_promotes_open_branches(session):
    goal, sub_open, leaf_open, sub_done = make_tree(session)
    service.complete_task(session, goal.id, strategy="detach")
    assert service.get_task(session, goal.id).status == "done"
    # open branch promoted to top level, still open, structure intact
    promoted = service.get_task(session, sub_open.id)
    assert promoted.parent_id is None
    assert promoted.status == "open"
    assert service.get_task(session, leaf_open.id).parent_id == sub_open.id
    # fully-done branch stays under the goal
    assert service.get_task(session, sub_done.id).parent_id == goal.id


def test_complete_bad_strategy(session):
    goal, *_ = make_tree(session)
    with pytest.raises(ValidationError):
        service.complete_task(session, goal.id, strategy="explode")


def test_reopen_only_affects_that_task(session):
    parent = service.create_task(session, "p")
    child = service.create_task(session, "c", parent_id=parent.id)
    service.complete_task(session, parent.id, strategy="cascade")
    reopened = service.reopen_task(session, parent.id)
    assert reopened.status == "open"
    assert reopened.completed_at is None
    assert service.get_task(session, child.id).status == "done"


# --- delete ---

def test_delete_leaf(session):
    task = service.create_task(session, "t")
    service.delete_task(session, task.id)
    with pytest.raises(NotFoundError):
        service.get_task(session, task.id)


def test_delete_with_children_requires_strategy(session):
    goal, sub_open, leaf_open, sub_done = make_tree(session)
    service.add_note(session, leaf_open.id, "a note")
    with pytest.raises(StrategyRequired) as exc:
        service.delete_task(session, goal.id)
    assert exc.value.descendants == 3
    assert exc.value.notes == 1


def test_delete_cascade_removes_subtree_and_notes(session):
    goal, sub_open, leaf_open, sub_done = make_tree(session)
    note = service.add_note(session, leaf_open.id, "n")
    service.delete_task(session, goal.id, strategy="cascade")
    for t in (goal, sub_open, leaf_open, sub_done):
        with pytest.raises(NotFoundError):
            service.get_task(session, t.id)
    with pytest.raises(NotFoundError):
        service.update_note(session, note.id, "gone")


def test_delete_detach_promotes_children(session):
    goal, sub_open, leaf_open, sub_done = make_tree(session)
    service.delete_task(session, goal.id, strategy="detach")
    with pytest.raises(NotFoundError):
        service.get_task(session, goal.id)
    assert service.get_task(session, sub_open.id).parent_id is None
    assert service.get_task(session, sub_done.id).parent_id is None
    assert service.get_task(session, leaf_open.id).parent_id == sub_open.id


# --- notes ---

def test_add_note(session):
    task = service.create_task(session, "t")
    note = service.add_note(session, task.id, "remember this")
    assert note.id is not None
    assert note.task_id == task.id
    assert note.content == "remember this"
    assert note.created_at is not None


def test_add_note_missing_task(session):
    with pytest.raises(NotFoundError):
        service.add_note(session, 999, "n")


def test_add_note_empty_content(session):
    task = service.create_task(session, "t")
    with pytest.raises(ValidationError):
        service.add_note(session, task.id, "  ")


def test_update_note(session):
    task = service.create_task(session, "t")
    note = service.add_note(session, task.id, "v1")
    updated = service.update_note(session, note.id, "v2")
    assert updated.content == "v2"


def test_delete_note(session):
    task = service.create_task(session, "t")
    note = service.add_note(session, task.id, "n")
    service.delete_note(session, note.id)
    with pytest.raises(NotFoundError):
        service.update_note(session, note.id, "x")


# --- tree listing / smart order / search ---

def test_list_tree_nests_children(session):
    goal, sub_open, leaf_open, sub_done = make_tree(session)
    tree = service.list_tree(session)
    assert [t["id"] for t in tree] == [goal.id]
    children = tree[0]["children"]
    assert {c["id"] for c in children} == {sub_open.id, sub_done.id}
    sub = next(c for c in children if c["id"] == sub_open.id)
    assert [g["id"] for g in sub["children"]] == [leaf_open.id]


def test_list_tree_includes_note_count(session):
    task = service.create_task(session, "t")
    service.add_note(session, task.id, "a")
    service.add_note(session, task.id, "b")
    tree = service.list_tree(session)
    assert tree[0]["note_count"] == 2


def test_smart_order_open_before_done_then_priority_due_created(session):
    done = service.create_task(session, "done first created")
    service.complete_task(session, done.id)
    no_meta = service.create_task(session, "no meta")
    due_late = service.create_task(session, "due late", due_date=date(2026, 9, 1))
    due_soon = service.create_task(session, "due soon", due_date=date(2026, 8, 1))
    high = service.create_task(session, "high", priority="high")
    med = service.create_task(session, "med", priority="medium")

    tree = service.list_tree(session)
    titles = [t["title"] for t in tree]
    assert titles == ["high", "med", "due soon", "due late", "no meta", "done first created"]


def test_list_tree_hide_completed(session):
    goal, sub_open, leaf_open, sub_done = make_tree(session)
    done_top = service.create_task(session, "done top")
    service.complete_task(session, done_top.id)

    tree = service.list_tree(session, include_completed=False)
    assert [t["id"] for t in tree] == [goal.id]
    # done branch with no open descendants is hidden
    assert {c["id"] for c in tree[0]["children"]} == {sub_open.id}


def test_list_tree_hide_completed_keeps_done_parent_of_open_task(session):
    parent = service.create_task(session, "p")
    child = service.create_task(session, "c", parent_id=parent.id)
    service.complete_task(session, parent.id, strategy="cascade")
    service.reopen_task(session, child.id)

    tree = service.list_tree(session, include_completed=False)
    assert [t["id"] for t in tree] == [parent.id]
    assert [c["id"] for c in tree[0]["children"]] == [child.id]


def test_list_tree_query_matches_title_and_description(session):
    a = service.create_task(session, "alpha")
    b = service.create_task(session, "beta", description="contains alpha keyword")
    service.create_task(session, "gamma")
    tree = service.list_tree(session, query="alpha")
    assert {t["id"] for t in tree} == {a.id, b.id}


def test_list_tree_query_keeps_ancestors_of_matches(session):
    goal = service.create_task(session, "goal")
    mid = service.create_task(session, "middle", parent_id=goal.id)
    hit = service.create_task(session, "needle", parent_id=mid.id)
    service.create_task(session, "unrelated")
    tree = service.list_tree(session, query="needle")
    assert [t["id"] for t in tree] == [goal.id]
    assert [c["id"] for c in tree[0]["children"]] == [mid.id]
    assert [g["id"] for g in tree[0]["children"][0]["children"]] == [hit.id]
