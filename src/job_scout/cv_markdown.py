"""A tiny Markdown reader for CVs and letters.

It understands only what a CV needs: headings, paragraphs, bullet lists, rules,
bold, italic and links. It produces plain data (no HTML), so the Jinja2 template
can autoescape every piece of text. Unknown syntax stays as visible text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

SpanKind = Literal["text", "strong", "em", "link", "br"]
BlockKind = Literal["h1", "h2", "h3", "p", "ul", "hr", "contact"]

_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
_RULE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_INLINE = re.compile(
    r"\*\*(?P<strong>.+?)\*\*"
    r"|__(?P<strong2>.+?)__"
    r"|\*(?P<em>[^*\s][^*]*?)\*"
    r"|(?<![\w])_(?P<em2>[^_\s][^_]*?)_(?![\w])"
    r"|\[(?P<label>[^\]]+)\]\((?P<href>[^)\s]+)\)"
)
_HEADING_KINDS: dict[int, BlockKind] = {1: "h1", 2: "h2", 3: "h3"}
_SAFE_HREF = re.compile(r"^(?:https?://|mailto:)", re.IGNORECASE)
_AUTOLINK = re.compile(
    r"(?P<url>(?:https?://|www\.)[^\s<>()\[\]]*[^\s<>()\[\].,;:!?'\"])"
    r"|(?P<mail>[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![\w-]))",
    re.IGNORECASE,
)
_BARE_DOMAIN = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,24}(?:/\S*)?$", re.IGNORECASE)
_CONTACT_SEP = re.compile(r"\s*[|\u00b7\u2022]\s*|\s+[-\u2013\u2014]\s+")
_DATE_TAIL = re.compile(r"^(?P<head>.*?)\s*\((?P<date>[^()]*)\)\s*$", re.DOTALL)
_DATE_RANGE = re.compile(
    r"(?:\d{4}|present|today|current|now)[^()]*?(?:[-\u2013\u2014]|\bto\b|\buntil\b)"
    r"[^()]*?(?:\d{4}|present|today|current|now)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Span:
    """A run of inline text."""

    text: str
    kind: SpanKind = "text"
    href: str = ""


@dataclass(frozen=True)
class Block:
    """One block: a heading, a paragraph (``spans``), a list (``items``) or a rule."""

    kind: BlockKind
    spans: tuple[Span, ...] = ()
    items: tuple[tuple[Span, ...], ...] = ()
    date: str = ""  # trailing "(2021 to 2023)" of an entry line, without the brackets


@dataclass
class Section:
    """A ``##`` heading and the blocks under it."""

    title: tuple[Span, ...]
    blocks: list[Block] = field(default_factory=list)


@dataclass
class Document:
    """Blocks before the first ``##`` (name, contact lines) plus the sections."""

    header: list[Block] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)


def parse_inline(text: str) -> tuple[Span, ...]:
    """Split one line of text into spans (bold, italic, links)."""
    spans: list[Span] = []
    position = 0
    for match in _INLINE.finditer(text):
        if match.start() > position:
            spans.append(Span(text[position : match.start()]))
        spans.append(_span_for(match))
        position = match.end()
    if position < len(text):
        spans.append(Span(text[position:]))
    return _autolink(spans)


def _autolink(spans: list[Span]) -> tuple[Span, ...]:
    """Turn bare http(s) URLs, ``www.`` addresses and e-mail addresses in plain text into links."""
    out: list[Span] = []
    for span in spans:
        if span.kind != "text":
            out.append(span)
            continue
        position = 0
        for match in _AUTOLINK.finditer(span.text):
            if match.start() > position:
                out.append(Span(span.text[position : match.start()]))
            found = match.group(0)
            href = f"mailto:{found}" if match.group("mail") else found
            if href.lower().startswith("www."):
                href = f"https://{href}"
            out.append(Span(found, "link", href))
            position = match.end()
        if position < len(span.text):
            out.append(Span(span.text[position:]))
    return tuple(out)


def _span_for(match: re.Match[str]) -> Span:
    groups = match.groupdict()
    if groups["strong"] or groups["strong2"]:
        return Span(groups["strong"] or groups["strong2"], "strong")
    if groups["em"] or groups["em2"]:
        return Span(groups["em"] or groups["em2"], "em")
    href = groups["href"]
    if _SAFE_HREF.match(href):
        return Span(groups["label"], "link", href)
    return Span(match.group(0))  # an unsafe link scheme stays as visible text


def _paragraph(lines: list[str]) -> Block:
    spans: list[Span] = []
    for index, line in enumerate(lines):
        if index:
            spans.append(Span("", "br"))
        spans.extend(parse_inline(line.strip()))
    return Block("p", tuple(spans))


def split_trailing_date(spans: tuple[Span, ...]) -> tuple[tuple[Span, ...], str]:
    """Split a trailing parenthesised date range off a role line.

    ``**Engineer, Acme** (2021 to 2023)`` gives the spans of ``Engineer, Acme`` and
    ``2021 to 2023``. Anything else returns the spans unchanged and ``""``.
    """
    if not spans or spans[-1].kind in ("link", "br"):
        return spans, ""
    last = spans[-1]
    match = _DATE_TAIL.match(last.text)
    if match is None or not _DATE_RANGE.search(match.group("date")):
        return spans, ""
    date = " ".join(match.group("date").split())
    head = match.group("head")
    kept = spans[:-1] + ((Span(head, last.kind),) if head.strip() else ())
    if not kept:
        return spans, ""
    return kept, date


def parse_markdown(text: str) -> list[Block]:
    """Parse Markdown into a flat list of blocks."""
    blocks: list[Block] = []
    paragraph: list[str] = []
    items: list[tuple[Span, ...]] = []

    def flush() -> None:
        if paragraph:
            blocks.append(_paragraph(paragraph))
            paragraph.clear()
        if items:
            blocks.append(Block("ul", items=tuple(items)))
            items.clear()

    for raw in _COMMENT.sub("", text).splitlines():
        line = raw.rstrip()
        heading, bullet = _HEADING.match(line), _BULLET.match(line)
        if not line.strip():
            flush()
        elif heading:
            flush()
            kind = _HEADING_KINDS[min(len(heading.group(1)), 3)]
            blocks.append(Block(kind, parse_inline(heading.group(2))))
        elif _RULE.match(line):
            flush()
            blocks.append(Block("hr"))
        elif bullet:
            if paragraph:
                flush()
            items.append(parse_inline(bullet.group(1).strip()))
        elif items and raw[:1].isspace():  # continuation line of a bullet
            items[-1] = (*items[-1], Span(" "), *parse_inline(line.strip()))
        else:
            if items:
                flush()
            paragraph.append(line)
    flush()
    return blocks


def _lines_of(spans: tuple[Span, ...]) -> list[tuple[Span, ...]]:
    lines: list[list[Span]] = [[]]
    for span in spans:
        if span.kind == "br":
            lines.append([])
        else:
            lines[-1].append(span)
    return [tuple(line) for line in lines]


def _split_items(line: tuple[Span, ...]) -> list[tuple[Span, ...]]:
    """Cut one contact line at ``|``, middle dots, bullets and spaced dashes."""
    items: list[list[Span]] = [[]]
    for span in line:
        if span.kind != "text":
            items[-1].append(span)
            continue
        pieces = _CONTACT_SEP.split(span.text)
        for index, piece in enumerate(pieces):
            if index:
                items.append([])
            if piece:
                items[-1].append(Span(piece))
    return [_link_bare_domain(tuple(item)) for item in items if item]


def _link_bare_domain(item: tuple[Span, ...]) -> tuple[Span, ...]:
    """``example.com/me`` on its own in a contact line becomes an https link."""
    if len(item) == 1 and item[0].kind == "text":
        text = item[0].text.strip()
        if _BARE_DOMAIN.match(text):
            return (Span(text, "link", f"https://{text}"),)
    return item


def _contact_blocks(block: Block) -> list[Block]:
    """Split a header paragraph into one block per line; lines with several items become
    ``contact`` blocks so the template can keep each item on one line."""
    blocks: list[Block] = []
    for line in _lines_of(block.spans):
        items = _split_items(line)
        if len(items) > 1:
            blocks.append(Block("contact", items=tuple(items)))
        elif line:
            blocks.append(Block("p", _link_bare_domain(line) if len(items) == 1 else line))
    return blocks


def _entry_block(block: Block) -> Block:
    """A one-line paragraph or ``###`` heading that ends in a date range gets ``date`` set."""
    if block.kind not in ("p", "h3") or any(s.kind == "br" for s in block.spans):
        return block
    spans, date = split_trailing_date(block.spans)
    return Block(block.kind, spans, block.items, date) if date else block


def to_document(blocks: list[Block], *, contact: bool = False) -> Document:
    """Group blocks into a header and ``##`` sections.

    With ``contact`` the header paragraphs are split into contact items (CV only).
    """
    document = Document()
    current: Section | None = None
    for block in blocks:
        if block.kind == "h2":
            current = Section(title=block.spans)
            document.sections.append(current)
        elif current is None:
            if contact and block.kind == "p":
                document.header.extend(_contact_blocks(block))
            else:
                document.header.append(block)
        else:
            current.blocks.append(_entry_block(block))
    return document


def parse_document(text: str, *, contact: bool = False) -> Document:
    """Markdown text straight to a ``Document``."""
    return to_document(parse_markdown(text), contact=contact)
