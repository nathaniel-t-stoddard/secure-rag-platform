"""Structure-aware parsers: every format becomes a title plus ordered sections.

A section is the unit a citation points at (a NIST control, a FAR subsection, a company document
heading). Its ``section_key`` is stable across re-ingestion, which is what the golden set labels:
``nist:ac-7``, ``far:3.104-4``, ``corvane:authentication-standard``.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from typing import Any

from selectolax.lexbor import LexborHTMLParser, LexborNode

WS = re.compile(r"\s+")
PARAM = re.compile(r"\{\{\s*insert:\s*param,\s*([\w.\-]+)\s*\}\}")
PDF_HEADING = re.compile(r"^\d{1,2}(?:\.\d{1,2})* [A-Z][^.!?]{1,80}$")
PDF_BULLETS = ("\x7f", "•", "\u2022", "- ", "* ")


class ParseError(ValueError):
    """The file could not be read as the declared format."""


@dataclass
class Section:
    section_key: str
    locator: str  # what a person would cite: "AC-7", "FAR 3.104-4", "Account lockout"
    heading: str
    paragraphs: list[str] = field(default_factory=list)


@dataclass
class ParsedDocument:
    title: str
    sections: list[Section]

    @property
    def word_count(self) -> int:
        return sum(len(p.split()) for s in self.sections for p in s.paragraphs)


def clean(text: str) -> str:
    return WS.sub(" ", text.replace("\xa0", " ")).strip()


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "section"


def table_rows_to_text(rows: list[list[str]]) -> list[str]:
    """``Severity: Critical; Fix within: 15 days`` - one line per row keeps each fact retrievable."""
    rows = [[clean(c) for c in r] for r in rows if any(clean(c) for c in r)]
    if len(rows) < 2:
        return [" | ".join(r) for r in rows]
    header = rows[0]
    out = []
    for row in rows[1:]:
        cells = [f"{h}: {v}" if h else v for h, v in zip(header, row, strict=False) if v]
        out.append("; ".join(cells) + ".")
    return out


# ---------------------------------------------------------------- NIST OSCAL


def parse_oscal_group(data: bytes) -> ParsedDocument:
    """One control family (an OSCAL ``group``) from the SP 800-53 catalog."""
    try:
        group = json.loads(data)
        family = group["title"]
        controls = group["controls"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ParseError(f"not an OSCAL control group: {exc}") from exc
    params: dict[str, dict[str, Any]] = {}
    _collect_params(controls, params)
    sections: list[Section] = []
    for control in controls:
        _control_sections(control, params, None, sections)
    return ParsedDocument(f"NIST SP 800-53 Rev. 5: {family} ({group['id'].upper()})", sections)


def _collect_params(controls: list[dict[str, Any]], out: dict[str, dict[str, Any]]) -> None:
    for c in controls:
        for p in c.get("params", []):
            out[p["id"]] = p
        _collect_params(c.get("controls", []), out)


def _render_param(pid: str, params: dict[str, dict[str, Any]], depth: int = 0) -> str:
    p = params.get(pid)
    if p is None or depth > 4:
        return "[Assignment: organization-defined value]"
    if "select" in p:
        how = "one or more" if p["select"].get("how-many") == "one-or-more" else "one"
        choices = [_render_prose(c, params, depth + 1).strip() for c in p["select"].get("choice", [])]
        return f"[Selection ({how}): {'; '.join(choices)}]"
    return f"[Assignment: organization-defined {p.get('label', 'value')}]"


def _render_prose(text: str, params: dict[str, dict[str, Any]], depth: int = 0) -> str:
    rendered = clean(PARAM.sub(lambda m: _render_param(m.group(1), params, depth), text))
    return re.sub(r"\s+([;,.:])", r"\1", rendered)


def _label(obj: dict[str, Any]) -> str | None:
    for p in obj.get("props", []):
        if p.get("name") == "label":
            return str(p["value"])
    return None


def _withdrawn(control: dict[str, Any]) -> bool:
    return any(p.get("name") == "status" and p.get("value") == "withdrawn" for p in control.get("props", []))


def _statement_lines(part: dict[str, Any], params: dict[str, dict[str, Any]], indent: int = 0) -> list[str]:
    lines = []
    prose = _render_prose(part.get("prose", ""), params)
    label = _label(part)
    if prose:
        lines.append(("  " * indent) + (f"{label} {prose}" if label else prose))
    for sub in part.get("parts", []):
        if sub.get("name") == "item":
            lines.extend(_statement_lines(sub, params, indent + (1 if prose else 0)))
    return lines


def _control_sections(
    control: dict[str, Any], params: dict[str, dict[str, Any]], parent: dict[str, Any] | None, out: list[Section]
) -> None:
    if _withdrawn(control):
        return
    label = _label(control) or control["id"].upper()
    heading = control["title"] if parent is None else f"{parent['title']} | {control['title']}"
    paragraphs: list[str] = []
    for part in control.get("parts", []):
        if part.get("name") == "statement":
            lines = _statement_lines(part, params)
            # Top-level items become their own paragraphs so a long control chunks between items.
            if lines:
                current = [f"Control: {lines[0].strip()}"] if not lines[0].startswith(" ") else ["Control:"]
                for line in lines[1:]:
                    if not line.startswith("  "):  # a new top-level item
                        paragraphs.append(" ".join(current))
                        current = [line.strip()]
                    else:
                        current.append(line.strip())
                paragraphs.append(" ".join(current))
        elif part.get("name") == "guidance":
            for i, para in enumerate(p for p in part.get("prose", "").split("\n\n") if p.strip()):
                paragraphs.append(("Discussion: " if i == 0 else "") + _render_prose(para, params))
    out.append(Section(f"nist:{control['id']}", label, heading, [p for p in paragraphs if p]))
    for enhancement in control.get("controls", []):
        _control_sections(enhancement, params, control, out)


# ---------------------------------------------------------------- FAR HTML


def parse_far_html(data: bytes) -> ParsedDocument:
    tree = LexborHTMLParser(data.decode("utf-8", errors="replace"))
    part = tree.css_first('article[data-part="part"]')
    if part is None:
        raise ParseError("no FAR part article found")
    number = part.attributes.get("data-part-number") or "?"
    sections: list[Section] = []
    for article in tree.css('article[data-part="section"], article[data-part="subsection"]'):
        num = article.attributes.get("data-part-number")
        heading_node = next((c for c in article.iter() if c.tag in {"h1", "h2", "h3", "h4", "h5", "h6"}), None)
        if not num or heading_node is None:
            continue
        span = heading_node.css_first("span")
        title = clean(heading_node.text(deep=True))
        if span is not None:
            title = clean(title.removeprefix(clean(span.text(deep=True))))
        body = next((c for c in article.iter() if c.tag == "div"), None)
        paragraphs = _html_blocks(body) if body is not None else []
        if paragraphs:
            sections.append(Section(f"far:{num}", f"FAR {num}", title.rstrip("."), paragraphs))
    subject = FAR_PART_TITLES.get(str(number), f"Part {number}")
    return ParsedDocument(f"FAR Part {number}: {subject}", sections)


FAR_PART_TITLES = {
    "3": "Improper Business Practices and Personal Conflicts of Interest",
    "4": "Administrative and Information Matters",
    "24": "Protection of Privacy and Freedom of Information",
    "39": "Acquisition of Information and Communication Technology",
}


def _html_blocks(node: LexborNode) -> list[str]:
    """Paragraph-level text of a container, in document order, without descending into nested articles."""
    out: list[str] = []
    for child in node.iter():
        tag = child.tag
        if tag == "article":
            continue
        if tag in {"p", "li", "dd", "dt", "blockquote", "pre"} or tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            text = clean(child.text(deep=True))
            if text:
                out.append(text)
        elif tag in {"ul", "ol", "dl", "div", "section", "main", "body"}:
            out.extend(_html_blocks(child))
        elif tag == "table":
            rows = [[c.text(deep=True) for c in tr.css("th, td")] for tr in child.css("tr")]
            out.extend(table_rows_to_text(rows))
    return out


# ---------------------------------------------------------------- company formats


def parse_markdown(data: bytes, doc_key: str) -> ParsedDocument:
    title, sections = "", []
    current: Section | None = None
    table: list[list[str]] = []
    bullets: list[str] = []

    def flush() -> None:
        nonlocal table, bullets
        if current is None:
            table, bullets = [], []
            return
        if table:
            current.paragraphs.extend(table_rows_to_text(table))
            table = []
        if bullets:
            current.paragraphs.extend(bullets)
            bullets = []

    for raw in data.decode("utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("# ") and not title:
            title = clean(line[2:])
        elif re.match(r"^#{2,6} ", line):
            flush()
            heading = clean(line.lstrip("#"))
            current = Section(f"corvane:{doc_key}", heading, heading)
            sections.append(current)
        elif line.startswith("|"):
            if re.fullmatch(r"\|(\s*:?-+:?\s*\|)+", line):
                continue
            table.append([c for c in line.strip("|").split("|")])
        elif line.startswith(("- ", "* ")):
            bullets.append(clean(line[2:]))
        elif line:
            flush()
            if current is None:
                current = Section(f"corvane:{doc_key}", "Introduction", "Introduction")
                sections.append(current)
            current.paragraphs.append(clean(line))
        else:
            flush()
    flush()
    return ParsedDocument(title or doc_key, [s for s in sections if s.paragraphs])


def parse_html(data: bytes, doc_key: str) -> ParsedDocument:
    tree = LexborHTMLParser(data.decode("utf-8", errors="replace"))
    for bad in tree.css("script, style, nav, noscript, template"):
        bad.decompose()
    h1 = tree.css_first("h1")
    title_tag = tree.css_first("title")
    title = clean(h1.text(deep=True)) if h1 else clean(title_tag.text()) if title_tag else doc_key
    root = tree.body
    if root is None:
        raise ParseError("empty HTML document")
    sections: list[Section] = []
    current = Section(f"corvane:{doc_key}", "Introduction", "Introduction")
    sections.append(current)
    for node in root.traverse(include_text=False):
        tag = node.tag
        if tag in {"h2", "h3", "h4"}:
            heading = clean(node.text(deep=True))
            current = Section(f"corvane:{doc_key}", heading, heading)
            sections.append(current)
        elif tag in {"p", "li"} and not _inside(node, {"li", "table"}):
            text = clean(node.text(deep=True))
            if text:
                current.paragraphs.append(text)
        elif tag == "table":
            rows = [[c.text(deep=True) for c in tr.css("th, td")] for tr in node.css("tr")]
            current.paragraphs.extend(table_rows_to_text(rows))
    return ParsedDocument(title, [s for s in sections if s.paragraphs])


def _inside(node: LexborNode, tags: set[str]) -> bool:
    parent = node.parent
    while parent is not None:
        if parent.tag in tags:
            return True
        parent = parent.parent
    return False


def parse_docx(data: bytes, doc_key: str) -> ParsedDocument:
    import docx  # python-docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises several unrelated types on bad input
        raise ParseError(f"not a readable DOCX file: {exc}") from exc
    title = clean(document.core_properties.title or "")
    sections: list[Section] = []
    current = Section(f"corvane:{doc_key}", "Introduction", "Introduction")
    sections.append(current)
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            text = clean(block.text)
            style = (block.style.name if block.style is not None else "") or ""
            if not text:
                continue
            if style == "Title":
                title = title or text
            elif style.startswith("Heading"):
                current = Section(f"corvane:{doc_key}", text, text)
                sections.append(current)
            else:
                current.paragraphs.append(text)
        elif isinstance(block, Table):
            rows = [[cell.text for cell in row.cells] for row in block.rows]
            current.paragraphs.extend(table_rows_to_text(rows))
    return ParsedDocument(title or doc_key, [s for s in sections if s.paragraphs])


def parse_pdf(data: bytes, doc_key: str) -> ParsedDocument:
    """Text PDFs. Numbered headings ("2 How quickly") start sections; otherwise one section per page."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        meta_title = clean(str(reader.metadata.title)) if reader.metadata and reader.metadata.title else ""
    except (PdfReadError, ValueError, KeyError) as exc:
        raise ParseError(f"not a readable PDF: {exc}") from exc
    lines = [(n + 1, line.strip()) for n, text in enumerate(pages) for line in text.splitlines() if line.strip()]
    if not lines:
        raise ParseError("PDF has no extractable text (scanned PDFs need OCR, which is out of scope)")
    title = meta_title or lines[0][1]
    if lines and clean(lines[0][1]) == title:
        lines = lines[1:]
    numbered = sum(1 for _, line in lines if PDF_HEADING.match(line)) >= 2
    sections: list[Section] = []
    current: Section | None = None
    para: list[str] = []

    def flush() -> None:
        nonlocal para
        if para and current is not None:
            current.paragraphs.append(clean(" ".join(para)))
        para = []

    for page, line in lines:
        if numbered and PDF_HEADING.match(line):
            flush()
            current = Section(f"corvane:{doc_key}", line, re.sub(r"^\d+(?:\.\d+)* ", "", line))
            sections.append(current)
            continue
        if not numbered and (current is None or current.locator != f"Page {page}"):
            flush()
            current = Section(f"corvane:{doc_key}", f"Page {page}", f"Page {page}")
            sections.append(current)
        if current is None:
            current = Section(f"corvane:{doc_key}", "Introduction", "Introduction")
            sections.append(current)
        if line.startswith(PDF_BULLETS):
            flush()
            para = [line.lstrip("".join(PDF_BULLETS)).strip()]
            flush()
        else:
            para.append(line)
            if line.endswith((".", ":", "?")):  # sentence-final line: likely a paragraph end
                flush()
    flush()
    return ParsedDocument(title, [s for s in sections if s.paragraphs])


def parse_text(data: bytes, doc_key: str) -> ParsedDocument:
    paragraphs = [clean(p) for p in data.decode("utf-8", errors="replace").split("\n\n") if p.strip()]
    if not paragraphs:
        raise ParseError("empty text file")
    return ParsedDocument(doc_key, [Section(f"corvane:{doc_key}", "Text", "Text", paragraphs)])


def parse(fmt: str, data: bytes, doc_key: str) -> ParsedDocument:
    parsers = {
        "oscal-json": lambda: parse_oscal_group(data),
        "far-html": lambda: parse_far_html(data),
        "markdown": lambda: parse_markdown(data, doc_key),
        "html": lambda: parse_html(data, doc_key),
        "docx": lambda: parse_docx(data, doc_key),
        "pdf": lambda: parse_pdf(data, doc_key),
        "text": lambda: parse_text(data, doc_key),
    }
    if fmt not in parsers:
        raise ParseError(f"unsupported format {fmt!r}")
    doc = parsers[fmt]()
    if not doc.sections:
        raise ParseError("no text found in document")
    return doc
