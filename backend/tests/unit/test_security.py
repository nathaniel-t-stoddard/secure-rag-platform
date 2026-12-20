from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest
from fastapi import HTTPException

from app.core.config import Settings
from app.core.security import PERSONAS, context_key, decode_token, issue_token, signed_context


def test_signed_context_is_verifiable_with_the_shared_key() -> None:
    key = b"k" * 32
    token = signed_context(PERSONAS["cfo"], key, now=1_000)
    payload_b64, sig = token.split(".")
    payload = base64.b64decode(payload_b64)
    assert hmac.new(key, payload, hashlib.sha256).hexdigest() == sig
    body = json.loads(payload)
    assert body == {
        "clearance": 3,
        "departments": ["FINANCE", "HR", "LEGAL"],
        "exp": 1_300,
        "groups": ["project-halyard", "uploader"],
        "sub": "cfo",
    }


def test_context_key_is_a_digest_of_the_configured_secret() -> None:
    s = Settings(context_signing_key="x" * 40)
    assert context_key(s) == hashlib.sha256(b"x" * 40).digest()


@pytest.mark.parametrize(
    ("persona", "classification", "departments", "ntk", "allowed"),
    [
        ("contractor", "PUBLIC", [], None, True),
        ("contractor", "INTERNAL", [], None, False),
        ("engineer", "INTERNAL", ["ENGINEERING"], None, True),
        ("engineer", "CONFIDENTIAL", ["SECURITY", "ENGINEERING"], None, False),  # clearance too low
        ("ciso", "CONFIDENTIAL", ["HR"], None, False),  # no shared department
        ("ciso", "RESTRICTED", ["SECURITY"], "ir-2026-014", True),
        ("cfo", "RESTRICTED", ["SECURITY"], "ir-2026-014", False),
        ("contracts", "CONFIDENTIAL", ["CONTRACTS"], "bid-nightjar", True),
        ("cfo", "CONFIDENTIAL", ["CONTRACTS"], "bid-nightjar", False),
        ("admin", "CONFIDENTIAL", ["HR"], None, False),  # administrators are not content superusers
    ],
)
def test_access_rule(persona: str, classification: str, departments: list[str], ntk: str | None, allowed: bool) -> None:
    assert PERSONAS[persona].can_read(classification, departments, ntk) is allowed


def test_tokens_round_trip_and_carry_no_attributes() -> None:
    s = Settings()
    user = decode_token(issue_token(PERSONAS["hr"], s), s)
    assert user.username == "hr" and user.clearance == "CONFIDENTIAL"


def test_tampered_token_is_rejected() -> None:
    s = Settings()
    token = issue_token(PERSONAS["hr"], s)
    with pytest.raises(HTTPException):
        decode_token(token[:-2] + ("AA" if not token.endswith("AA") else "BB"), s)


def test_production_refuses_default_secrets_a_process_uses() -> None:
    prod = Settings(environment="production")
    prod.require_private_secrets()  # the worker uses neither secret, so it starts without them
    with pytest.raises(ValueError, match="JWT_SECRET"):
        prod.require_private_secrets("jwt_secret", "context_signing_key")
    with pytest.raises(ValueError, match="CONTEXT_SIGNING_KEY"):
        Settings(environment="production", jwt_secret="p" * 40).require_private_secrets(
            "jwt_secret", "context_signing_key"
        )
    Settings(environment="production", context_signing_key="c" * 40).require_private_secrets("context_signing_key")
    Settings(environment="local").require_private_secrets("jwt_secret", "context_signing_key")


def test_short_secrets_are_rejected_in_every_environment() -> None:
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(jwt_secret="short")
    with pytest.raises(ValueError, match="CONTEXT_SIGNING_KEY"):
        Settings(context_signing_key="short")
