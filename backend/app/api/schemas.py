from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.security import User
from app.retrieval.search import Mode


class PersonaOut(BaseModel):
    username: str
    displayName: str
    title: str
    clearance: str
    departments: list[str]
    needToKnow: list[str]
    roles: list[str]


def persona_out(u: User) -> PersonaOut:
    roles = [g for g in u.groups if g in ("admin", "uploader")]
    return PersonaOut(
        username=u.username,
        displayName=u.display_name,
        title=u.title,
        clearance=u.clearance,
        departments=u.departments,
        needToKnow=[g for g in u.groups if g not in roles],
        roles=roles,
    )


class DemoLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=40)


class LoginResponse(BaseModel):
    token: str
    user: PersonaOut


class ChatRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    mode: Mode = "hybrid_rerank"
    extractive: bool = False  # skip the model even when one is available


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    mode: Mode = "hybrid_rerank"
    limit: int = Field(default=10, ge=1, le=30)


class UploadResponse(BaseModel):
    documentId: str
    jobId: int
    status: str
