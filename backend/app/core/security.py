"""Demo personas, bearer tokens, and the signed access context Postgres enforces.

Each persona has a clearance, departments and need-to-know groups. The API never filters documents
itself: it signs the user's access context with ``CONTEXT_SIGNING_KEY`` and sets it on the database
transaction (``rag.ctx``). Row-level security policies verify the signature inside Postgres
(``rag_ctx()``) before using any of it, so a query that forgets a filter, or SQL that sets its own
context, sees nothing it shouldn't. The app's database role cannot read the key.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.core.config import Settings, get_settings

Classification = Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"]
RANK: dict[str, int] = {"PUBLIC": 0, "INTERNAL": 1, "CONFIDENTIAL": 2, "RESTRICTED": 3}
DEPARTMENTS = ["ENGINEERING", "SECURITY", "HR", "LEGAL", "FINANCE", "CONTRACTS"]
NEED_TO_KNOW = ["bid-nightjar", "ir-2026-014", "project-halyard"]
CONTEXT_TTL_S = 300


class User(BaseModel):
    username: str
    display_name: str
    title: str
    clearance: Classification
    departments: list[str]
    groups: list[str]  # need-to-know groups plus roles: "uploader", "admin"

    @property
    def is_admin(self) -> bool:
        return "admin" in self.groups

    @property
    def can_upload(self) -> bool:
        return "uploader" in self.groups

    def can_read(self, classification: str, departments: list[str], need_to_know: str | None) -> bool:
        """The same rule as the database's ``rag_can_read_ctx``; used only for labels in the UI and tests."""
        return (
            RANK[classification] <= RANK[self.clearance]
            and (not departments or bool(set(departments) & set(self.departments)))
            and (need_to_know is None or need_to_know in self.groups)
        )


PERSONAS: dict[str, User] = {
    "contractor": User(
        username="contractor",
        display_name="Riley Park",
        title="Help desk contractor",
        clearance="PUBLIC",
        departments=[],
        groups=[],
    ),
    "engineer": User(
        username="engineer",
        display_name="Dana Whitfield",
        title="Software engineer",
        clearance="INTERNAL",
        departments=["ENGINEERING"],
        groups=[],
    ),
    "hr": User(
        username="hr",
        display_name="Priya Raman",
        title="HR business partner",
        clearance="CONFIDENTIAL",
        departments=["HR"],
        groups=["uploader"],
    ),
    "contracts": User(
        username="contracts",
        display_name="Marcus Lee",
        title="Contracts manager",
        clearance="CONFIDENTIAL",
        departments=["CONTRACTS", "LEGAL"],
        groups=["bid-nightjar", "uploader"],
    ),
    "ciso": User(
        username="ciso",
        display_name="Elena Ortiz",
        title="Chief information security officer",
        clearance="RESTRICTED",
        departments=["SECURITY", "ENGINEERING"],
        groups=["ir-2026-014", "uploader"],
    ),
    "cfo": User(
        username="cfo",
        display_name="Tom Becker",
        title="Chief financial officer",
        clearance="RESTRICTED",
        departments=["FINANCE", "LEGAL", "HR"],
        groups=["project-halyard", "uploader"],
    ),
    "admin": User(
        username="admin",
        display_name="Sam Okoro",
        title="Platform administrator",
        clearance="INTERNAL",
        departments=[],
        groups=["admin", "uploader"],
    ),
}

_bearer = HTTPBearer(auto_error=False)
ALGORITHM = "HS256"
ISSUER = "secure-rag-platform"


def issue_token(user: User, settings: Settings) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": user.username,
        "name": user.display_name,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_ttl_minutes)).timestamp()),
        "iss": ISSUER,
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def decode_token(token: str, settings: Settings) -> User:
    try:
        claims = jwt.decode(token, settings.jwt_secret.get_secret_value(), algorithms=[ALGORITHM], issuer=ISSUER)
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc
    persona = PERSONAS.get(str(claims.get("sub")))
    if persona is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown principal")
    return persona  # attributes come from the directory (here: PERSONAS), never from the token


async def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    if creds is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Missing bearer token", headers={"WWW-Authenticate": "Bearer"}
        )
    return decode_token(creds.credentials, settings)


CurrentUser = Annotated[User, Depends(current_user)]


def signed_context(user: User, key: bytes, now: float | None = None) -> str:
    """``base64(json).hex(hmac_sha256(key, json))`` - verified by ``rag_ctx()`` in Postgres."""
    body = {
        "sub": user.username,
        "clearance": RANK[user.clearance],
        "departments": sorted(user.departments),
        "groups": sorted(user.groups),
        "exp": int((now or time.time()) + CONTEXT_TTL_S),
    }
    payload = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    sig = hmac.new(key, payload, hashlib.sha256).hexdigest()
    return base64.b64encode(payload).decode() + "." + sig


def context_key(settings: Settings) -> bytes:
    return hashlib.sha256(settings.context_signing_key.get_secret_value().encode()).digest()
