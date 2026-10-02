from fastapi import HTTPException
from pydantic import BaseModel


class TaskCreate(BaseModel):
    """Create schema for Task"""

    title: str
    description: str = ""


class TaskUpdate(BaseModel):
    """Update schema for Task"""

    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None


class TaskFilterParams(BaseModel):
    """Filter parameters for Task"""

    status: str | None = None


def create_title_validator(calls, invalid_title):
    def validator(payload, repository):
        calls.append(payload.title)
        if payload.title == invalid_title:
            raise HTTPException(status_code=400, detail="Invalid title")

    return validator


def update_title_validator(calls, invalid_title):
    def validator(model, model_update, repository):
        calls.append(model_update.title)
        if model_update.title == invalid_title:
            raise HTTPException(status_code=400, detail="Invalid update")

    return validator
