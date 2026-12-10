from pydantic import BaseModel
from datetime import datetime
from uuid import UUID


class TeamsCreate(BaseModel):
    name: str
    description: str
