from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from todo_app import service
from todo_app.schemas import (
    CompleteIn,
    NoteIn,
    NoteOut,
    Strategy,
    TaskCreateIn,
    TaskDetailOut,
    TaskOut,
    TaskPatchIn,
    TreeNodeOut,
)

router = APIRouter(prefix="/api")


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        yield session


@router.get("/tasks", response_model=list[TreeNodeOut])
def list_tasks(
    query: str | None = None,
    include_completed: bool = True,
    session: Session = Depends(get_session),
):
    return service.list_tree(session, include_completed=include_completed, query=query)


@router.post("/tasks", response_model=TaskOut, status_code=201)
def create_task(payload: TaskCreateIn, session: Session = Depends(get_session)):
    return service.create_task(
        session,
        payload.title,
        parent_id=payload.parent_id,
        description=payload.description,
        priority=payload.priority,
        due_date=payload.due_date,
    )


@router.get("/tasks/{task_id}", response_model=TaskDetailOut)
def get_task(task_id: int, session: Session = Depends(get_session)):
    return service.get_task(session, task_id)


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: int, payload: TaskPatchIn, session: Session = Depends(get_session)):
    fields = payload.model_dump(exclude_unset=True)
    return service.update_task(session, task_id, **fields)


@router.delete("/tasks/{task_id}", status_code=204)
def delete_task(
    task_id: int,
    strategy: Strategy | None = None,
    session: Session = Depends(get_session),
):
    service.delete_task(session, task_id, strategy=strategy)


@router.post("/tasks/{task_id}/complete", response_model=TaskOut)
def complete_task(
    task_id: int,
    payload: CompleteIn | None = None,
    session: Session = Depends(get_session),
):
    strategy = payload.strategy if payload else None
    return service.complete_task(session, task_id, strategy=strategy)


@router.post("/tasks/{task_id}/reopen", response_model=TaskOut)
def reopen_task(task_id: int, session: Session = Depends(get_session)):
    return service.reopen_task(session, task_id)


@router.post("/tasks/{task_id}/notes", response_model=NoteOut, status_code=201)
def add_note(task_id: int, payload: NoteIn, session: Session = Depends(get_session)):
    return service.add_note(session, task_id, payload.content)


@router.patch("/notes/{note_id}", response_model=NoteOut)
def update_note(note_id: int, payload: NoteIn, session: Session = Depends(get_session)):
    return service.update_note(session, note_id, payload.content)


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: int, session: Session = Depends(get_session)):
    service.delete_note(session, note_id)
