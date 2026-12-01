from pydantic import BaseModel, Field
from datetime import date
from uuid import UUID
from typing import Literal


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    team_id: UUID | None = None
    status: Literal[
        "planned",
        "active",
        "completed",
        "cancelled"
    ] | None = None
    start_date: date | None = None
    due_date: date | None = None


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    team_id: UUID | None = None
    status: str = "planned"
    start_date: date | None = None
    due_date: date | None = None
    
class ProjectMemberCreate(BaseModel):
    username: str
    