from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

Priority = Literal["low", "medium", "high"]
Strategy = Literal["cascade", "detach"]


class TaskCreateIn(BaseModel):
    title: str
    parent_id: int | None = None
    description: str | None = None
    priority: Priority | None = None
    due_date: date | None = None


class TaskPatchIn(BaseModel):
    """Omitted fields are left unchanged; explicit null clears the field."""
    title: str | None = None
    parent_id: int | None = None
    description: str | None = None
    priority: Priority | None = None
    due_date: date | None = None


class CompleteIn(BaseModel):
    strategy: Strategy | None = None


class NoteIn(BaseModel):
    content: str


class NoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int
    content: str
    created_at: datetime
    updated_at: datetime


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int | None
    title: str
    description: str | None
    status: str
    priority: str | None
    due_date: date | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class TaskDetailOut(TaskOut):
    notes: list[NoteOut]


class TreeNodeOut(TaskOut):
    note_count: int
    children: list["TreeNodeOut"]
