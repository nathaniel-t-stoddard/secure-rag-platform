"""Personal-data redaction, applied at ingest so no copy of the data reaches the index or a model.

Redacted: US social security numbers, payment card numbers (Luhn-checked), bank account numbers
written next to "account", and personal phone numbers. Kept on purpose: toll-free numbers and
role email addresses (security@, soc@), which are the content of many policies. The original file
stays in ``documents.content``, which only the ingestion worker reads.
"""

from __future__ import annotations

import re
from collections import Counter

SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
BANK = re.compile(r"\b(?:account|acct)\.?(?:\s+(?:number|no\.?|#))?\s*[:#]?\s*(\d{6,17})\b", re.I)
PHONE = re.compile(r"(?<![\d.-])(?:\+?1[- ])?\(?([2-9]\d{2})\)?[- ](\d{3})-(\d{4})(?![\d-])")
TOLL_FREE = {"800", "833", "844", "855", "866", "877", "888"}


def luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def redact(text: str) -> tuple[str, dict[str, int]]:
    counts: Counter[str] = Counter()

    def sub_ssn(m: re.Match[str]) -> str:
        counts["ssn"] += 1
        return "[REDACTED SSN]"

    def sub_card(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and luhn_ok(digits):
            counts["card"] += 1
            return "[REDACTED CARD]"
        return m.group(0)

    def sub_bank(m: re.Match[str]) -> str:
        counts["bank_account"] += 1
        return m.group(0).replace(m.group(1), "[REDACTED ACCOUNT]")

    def sub_phone(m: re.Match[str]) -> str:
        if m.group(1) in TOLL_FREE:
            return m.group(0)
        counts["phone"] += 1
        return "[REDACTED PHONE]"

    text = SSN.sub(sub_ssn, text)
    text = CARD.sub(sub_card, text)
    text = BANK.sub(sub_bank, text)
    text = PHONE.sub(sub_phone, text)
    return text, dict(counts)
