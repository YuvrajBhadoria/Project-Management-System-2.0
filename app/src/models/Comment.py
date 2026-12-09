from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID
from datetime import datetime

class CreateComment(BaseModel):
    content: str = Field(min_length=1)
        
class UpdateComment(BaseModel):
    id: UUID
    content: str = Field(min_length=1)

