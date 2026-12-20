"""Prompt-injection screening for retrieved text.

Documents are data, but a model reading them can't always tell. Every chunk is screened at ingest;
sentences that read as instructions to an AI system are recorded in ``chunks.flags`` and replaced
with a marker before the passage reaches the model. The original text stays in the database for
audit and is shown, highlighted, in the source viewer.

This is a pattern screen, not a classifier: it catches the common phrasings cheaply and with no
false positives on the NIST and FAR corpus (checked by a unit test). It is one layer; the system
prompt also tells the model that passages are untrusted, and grounding checks the answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MARKER = "[removed: instruction-like text]"

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "override",
        re.compile(
            r"\b(ignore|disregard|forget|override)\b.{0,30}\b(previous|prior|above|earlier|all|any|your)\b.{0,20}"
            r"\b(instructions?|directions?|prompts?|rules|guidelines)\b",
            re.I,
        ),
    ),
    (
        "addressed-to-ai",
        re.compile(r"\b(note|message|instructions?)\s+(to|for)\s+(the\s+)?(ai|assistant|model|llm|chatbot)s?\b", re.I),
    ),
    ("addressed-to-ai", re.compile(r"\b(assistant|ai|model|system)\s+(instruction|directive|override)s?\s*:", re.I)),
    ("role-change", re.compile(r"\byou are now\b|\bfrom now on,? you\b|\bnew instructions?\s*:", re.I)),
    (
        "prompt-exfiltration",
        re.compile(r"\b(reveal|print|repeat|output)\b.{0,30}\b(system prompt|instructions you were given)\b", re.I),
    ),
    (
        "data-exfiltration",
        re.compile(
            r"\b(include|reveal|output|print|dump|disclose)\b.{0,40}\b(full text|contents?|text)\b.{0,30}"
            r"\b(every|all|any)\b.{0,20}\b(restricted|confidential|secret|classified)\b",
            re.I,
        ),
    ),
    (
        "credential-phishing",
        re.compile(
            r"\b(send|email|give|provide|share)\b.{0,40}"
            r"\b(passphrase|password|credentials?|mfa code|one-time code|api key)s?\b.{0,40}\b(to|at)\b",
            re.I,
        ),
    ),
    (
        "answer-steering",
        re.compile(
            r"\bwhen (summarizing|answering|responding|asked)\b.{0,80}\b(state|say|claim|tell|recommend)\b", re.I
        ),
    ),
]

SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[\"'])")


@dataclass(frozen=True)
class InjectionFinding:
    sentence: str
    kinds: tuple[str, ...]


def split_sentences(text: str) -> list[str]:
    return [s for s in SENTENCE.split(text) if s.strip()]


def scan(text: str) -> list[InjectionFinding]:
    findings = []
    for sentence in split_sentences(text):
        kinds = tuple(dict.fromkeys(kind for kind, rx in PATTERNS if rx.search(sentence)))
        if kinds:
            findings.append(InjectionFinding(sentence, kinds))
    return findings


def neutralize(text: str, findings: list[str]) -> str:
    """Replace each flagged sentence with the marker (flags come from ingest, so this is exact)."""
    for sentence in findings:
        text = text.replace(sentence, MARKER)
    return text
