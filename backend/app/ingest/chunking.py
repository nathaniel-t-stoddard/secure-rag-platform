"""Structure-aware chunking: chunks never cross a section, and split between paragraphs first."""

from __future__ import annotations

from dataclasses import dataclass

from app.guard.injection import split_sentences
from app.ingest.parsers import ParsedDocument

# Contextual prefix for embeddings and reranking. Company documents rarely name the company, but
# employees' questions do ("Which company is Corvane planning to acquire?").
SOURCE_CONTEXT = {
    "company": "Corvane Federal Systems internal document",
    "upload": "Corvane Federal Systems internal document",
    "nist": "NIST SP 800-53 Revision 5 security control",
    "far": "Federal Acquisition Regulation",
}

TARGET_WORDS = 180
MAX_WORDS = 260


def context_header(prefix: str, title: str, locator: str, heading: str) -> str:
    where = heading if locator == heading else f"{locator} {heading}"
    return f"{prefix}: {title}\n{where}" if prefix else f"{title}\n{where}"


@dataclass
class Chunk:
    ord: int
    section_key: str
    locator: str
    heading: str
    text: str

    @property
    def word_count(self) -> int:
        return len(self.text.split())

    def embedding_text(self, title: str, prefix: str = "") -> str:
        """Contextual header: a passage about "lockout" is findable as AC-7 of the access control family."""
        return f"{context_header(prefix, title, self.locator, self.heading)}\n{self.text}"


def _split_long(paragraph: str) -> list[str]:
    if len(paragraph.split()) <= MAX_WORDS:
        return [paragraph]
    pieces: list[str] = []
    current: list[str] = []
    for sentence in split_sentences(paragraph):
        if current and len(" ".join([*current, sentence]).split()) > TARGET_WORDS:
            pieces.append(" ".join(current))
            current = []
        current.append(sentence)
    if current:
        pieces.append(" ".join(current))
    return pieces


def chunk_document(doc: ParsedDocument) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in doc.sections:
        paragraphs = [piece for p in section.paragraphs for piece in _split_long(p)]
        current: list[str] = []
        for para in paragraphs:
            words = sum(len(p.split()) for p in current)
            if current and words + len(para.split()) > TARGET_WORDS:
                chunks.append(
                    Chunk(len(chunks), section.section_key, section.locator, section.heading, "\n\n".join(current))
                )
                current = []
            current.append(para)
        if current:
            chunks.append(
                Chunk(len(chunks), section.section_key, section.locator, section.heading, "\n\n".join(current))
            )
    return chunks
