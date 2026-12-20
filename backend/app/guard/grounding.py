"""Post-answer grounding check: is each claim cited, and does every number appear in the sources?

Cheap and deterministic, so it runs on every answer. It does not judge whether a citation supports
its sentence semantically. Offline, the eval's fact recall checks answers for the facts each golden
question expects; a model-graded support check is a next step once live answers are recorded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

NUMBER = re.compile(r"(?<![\w.])\$?\d[\d,]*(?:\.\d+)?%?")
MIN_CLAIM_WORDS = 6


@dataclass
class Grounding:
    claims: int
    cited_claims: int
    unsupported_numbers: list[str] = field(default_factory=list)

    @property
    def cited_ratio(self) -> float:
        return 1.0 if self.claims == 0 else self.cited_claims / self.claims

    @property
    def grounded(self) -> bool:
        return self.cited_ratio >= 0.8 and not self.unsupported_numbers

    def to_dict(self) -> dict[str, Any]:
        return {
            "claims": self.claims,
            "citedClaims": self.cited_claims,
            "unsupportedNumbers": list(self.unsupported_numbers),
            "citedRatio": round(self.cited_ratio, 3),
            "grounded": self.grounded,
        }


def _numbers(text: str) -> set[str]:
    return {n.strip("$%").replace(",", "") for n in NUMBER.findall(text)}


def check(blocks: list[dict[str, Any]], source_texts: list[str]) -> Grounding:
    claims = cited = 0
    answer_numbers: set[str] = set()
    for block in blocks:
        text = block.get("text", "")
        if len(text.split()) >= MIN_CLAIM_WORDS:
            claims += 1
            if block.get("citations"):
                cited += 1
        answer_numbers |= _numbers(text)
    available = set().union(*(_numbers(t) for t in source_texts)) if source_texts else set()
    # list markers ("1.") and single digits are rarely claims; only flag numbers with 2+ digits or units
    unsupported = sorted(n for n in answer_numbers - available if len(n.replace(".", "")) >= 2)
    return Grounding(claims, cited, unsupported)
