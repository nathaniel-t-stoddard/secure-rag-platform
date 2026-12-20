from __future__ import annotations

import pytest

from app.services.answer import identifiers


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What caused incident IR-2026-014?", {"IR-2026-014"}),
        ("What does AC-2(3) require?", {"AC-2(3)"}),
        ("When is clause 52.203-8 required?", {"52.203-8"}),
        ("What does NIST SP 800-53 require for passwords?", set()),
        ("What is the FY2027 revenue forecast?", set()),
        ("How many positions will the Q1 2027 workforce plan eliminate?", set()),
    ],
)
def test_identifiers_are_case_control_and_clause_numbers(question: str, expected: set[str]) -> None:
    assert identifiers(question) == expected
