from __future__ import annotations

import json

import pytest

from app.core.config import REPO_ROOT
from app.ingest.chunking import MAX_WORDS, chunk_document
from app.ingest.parsers import ParsedDocument, ParseError, Section, parse, table_rows_to_text

SAMPLE = REPO_ROOT / "data/sample"
CORPUS = REPO_ROOT / "data/corpus"
FORMATS = {"md": "markdown", "html": "html", "docx": "docx", "pdf": "pdf"}


def nist_group(group_id: str) -> bytes:
    catalog = json.loads((SAMPLE / "nist-sp800-53r5-excerpt.json").read_text())["catalog"]
    return json.dumps(next(g for g in catalog["groups"] if g["id"] == group_id)).encode()


def test_nist_control_renders_parameters_like_the_published_text() -> None:
    doc = parse("oscal-json", nist_group("ac"), "ac")
    assert doc.title == "NIST SP 800-53 Rev. 5: Access Control (AC)"
    ac7 = next(s for s in doc.sections if s.section_key == "nist:ac-7")
    assert ac7.locator == "AC-7"
    assert ac7.heading == "Unsuccessful Logon Attempts"
    body = " ".join(ac7.paragraphs)
    assert "[Assignment: organization-defined number] consecutive invalid logon attempts" in body
    assert "[Selection (one or more): lock the account or node for" in body
    assert "{{" not in body
    assert any(p.startswith("Discussion:") for p in ac7.paragraphs)


def test_nist_enhancements_are_their_own_sections_and_withdrawn_controls_are_skipped() -> None:
    doc = parse("oscal-json", nist_group("ac"), "ac")
    keys = {s.section_key for s in doc.sections}
    enhancement = next(s for s in doc.sections if s.section_key == "nist:ac-2.3")
    assert enhancement.locator == "AC-2(3)"
    assert enhancement.heading == "Account Management | Disable Accounts"
    assert "nist:ac-13" not in keys  # AC-13 is withdrawn in Rev. 5


def test_far_sections_keep_numbering_and_skip_nested_articles() -> None:
    doc = parse("far-html", (SAMPLE / "far-part-3-excerpt.html").read_bytes(), "3")
    assert doc.title.startswith("FAR Part 3:")
    section = next(s for s in doc.sections if s.section_key == "far:3.104-4")
    assert section.locator == "FAR 3.104-4"
    assert section.paragraphs[0].startswith("(a) Except as specifically provided")
    # 3.104 itself is only a heading over its subsections, so it has no section of its own
    assert "far:3.104" not in {s.section_key for s in doc.sections}


@pytest.mark.parametrize(
    "entry", json.loads((CORPUS / "manifest.json").read_text())["documents"], ids=lambda e: e["key"]
)
def test_every_company_document_parses_with_its_title(entry: dict[str, str]) -> None:
    doc = parse(FORMATS[entry["format"]], (CORPUS / entry["file"]).read_bytes(), entry["key"])
    assert doc.title == entry["title"]
    assert doc.sections and all(s.section_key == f"corvane:{entry['key']}" for s in doc.sections)
    assert doc.word_count > 20


def test_docx_tables_become_one_line_per_row() -> None:
    doc = parse("docx", (CORPUS / "secure-sdlc-standard.docx").read_bytes(), "secure-sdlc-standard")
    lines = [p for s in doc.sections for p in s.paragraphs]
    assert "Severity: Critical; Fix within: 15 days." in lines


def test_pdf_numbered_headings_and_bullets() -> None:
    doc = parse("pdf", (CORPUS / "incident-reporting-procedure.pdf").read_bytes(), "incident-reporting-procedure")
    assert [s.locator for s in doc.sections] == [
        "1 When to report",
        "2 How quickly",
        "3 What to do while you wait",
        "4 Customer notification",
    ]
    wait = doc.sections[2].paragraphs
    assert wait[0] == "Do not power off an affected computer; disconnect it from the network instead."


def test_table_rows_to_text_pairs_cells_with_headers() -> None:
    assert table_rows_to_text([["Level", "Meaning"], ["PUBLIC", "Approved for release"]]) == [
        "Level: PUBLIC; Meaning: Approved for release."
    ]


def test_bad_inputs_raise_parse_error() -> None:
    with pytest.raises(ParseError):
        parse("pdf", b"not a pdf", "x")
    with pytest.raises(ParseError):
        parse("docx", b"PK not really", "x")
    with pytest.raises(ParseError):
        parse("oscal-json", b"{}", "x")
    with pytest.raises(ParseError):
        parse("exe", b"", "x")


def test_chunks_stay_inside_sections_and_under_the_size_cap() -> None:
    long_para = " ".join(f"Sentence number {i} is here." for i in range(200))
    doc = ParsedDocument("T", [Section("k:a", "A", "A", ["short", long_para]), Section("k:b", "B", "B", ["tail"])])
    chunks = chunk_document(doc)
    assert [c.ord for c in chunks] == list(range(len(chunks)))
    assert all(c.word_count <= MAX_WORDS for c in chunks)
    assert chunks[-1].section_key == "k:b" and chunks[-1].text == "tail"
    assert chunks[0].embedding_text("T").startswith("T\nA\nshort")
    assert chunks[0].embedding_text("T", "Ctx").startswith("Ctx: T\nA\n")
