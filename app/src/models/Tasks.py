from pydantic import BaseModel, Field
from datetime import date
from uuid import UUID
from typing import Literal


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    description: str | None = None
    due_date: date | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = None
    due_date: date | None = None
    priority: str | None = None


class TaskAssign(BaseModel):
    username: str | None = None


class TaskStatusUpdate(BaseModel):
    status: Literal["todo", "in_progress", "completed"]


class BulkTaskUpdate(BaseModel):

    task_ids: list[UUID]
    status: Literal["todo", "in_progress", "completed"] | None = None
    priority: str | None = None
    assigned_to: UUID | None = None
    due_date: date | None = None
