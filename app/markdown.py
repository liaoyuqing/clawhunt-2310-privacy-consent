"""Small Markdown renderer with an HTML whitelist.

The renderer escapes the source before applying any formatting, so raw HTML in
content_md can never reach the response. Only the tags in ALLOWED_TAGS are ever
produced.
"""

from __future__ import annotations

import html
import re

ALLOWED_TAGS = frozenset(
    {
        "a",
        "blockquote",
        "br",
        "code",
        "em",
        "h1",
        "h2",
        "h3",
        "hr",
        "li",
        "ol",
        "p",
        "pre",
        "strong",
        "ul",
    }
)

FENCE = "```"
TICK = "`"

_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
_SAFE_HREF = re.compile(r"^(https?://)", re.IGNORECASE)
_UNSAFE_HREF_CHARS = re.compile(r"[\"'<>\x60]")
_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_ITALIC = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)")
_CODE = re.compile(r"`([^`\n]+)`")
_HEADING = re.compile(r"^(#{1,3})\s+(.*)$")
_UNORDERED = re.compile(r"^[-*]\s+")
_ORDERED = re.compile(r"^\d+[.)]\s+")
_HR = re.compile(r"^(-{3,}|\*{3,})$")


def _escape(text: str) -> str:
    return html.escape(text, quote=False)


def _link(label: str, href: str) -> str:
    if not _SAFE_HREF.match(href) or _UNSAFE_HREF_CHARS.search(href):
        return label
    return f'<a href="{href}" rel="noopener nofollow">{label}</a>'


def _inline(escaped: str) -> str:
    rendered = _CODE.sub(lambda m: f"<code>{m.group(1)}</code>", escaped)
    rendered = _BOLD.sub(lambda m: f"<strong>{m.group(1)}</strong>", rendered)
    rendered = _ITALIC.sub(lambda m: f"<em>{m.group(1)}</em>", rendered)
    return _LINK.sub(lambda m: _link(m.group(1), m.group(2)), rendered)


def markdown_to_html(source: str) -> str:
    """Render Markdown to a whitelisted HTML subset."""

    if not source or not source.strip():
        return ""

    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[str] = []
    paragraph: list[str] = []
    index = 0

    def flush_paragraph() -> None:
        if not paragraph:
            return
        text = " ".join(part.strip() for part in paragraph if part.strip())
        paragraph.clear()
        if text:
            blocks.append(f"<p>{_inline(_escape(text))}</p>")

    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()

        if stripped.startswith(FENCE):
            flush_paragraph()
            index += 1
            code_lines: list[str] = []
            while index < len(lines) and not lines[index].strip().startswith(FENCE):
                code_lines.append(lines[index])
                index += 1
            index += 1
            blocks.append("<pre><code>" + _escape("\n".join(code_lines)) + "</code></pre>")
            continue

        if not stripped:
            flush_paragraph()
            index += 1
            continue

        heading = _HEADING.match(stripped)
        if heading is not None:
            flush_paragraph()
            level = len(heading.group(1))
            blocks.append(f"<h{level}>{_inline(_escape(heading.group(2)))}</h{level}>")
            index += 1
            continue

        if _HR.match(stripped):
            flush_paragraph()
            blocks.append("<hr />")
            index += 1
            continue

        if stripped.startswith(">"):
            flush_paragraph()
            quote: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote.append(lines[index].strip()[1:].strip())
                index += 1
            blocks.append("<blockquote><p>" + _inline(_escape(" ".join(quote))) + "</p></blockquote>")
            continue

        if _UNORDERED.match(stripped):
            flush_paragraph()
            items: list[str] = []
            while index < len(lines) and _UNORDERED.match(lines[index].strip()):
                items.append(_UNORDERED.sub("", lines[index].strip()))
                index += 1
            rendered = "".join(f"<li>{_inline(_escape(item))}</li>" for item in items)
            blocks.append(f"<ul>{rendered}</ul>")
            continue

        if _ORDERED.match(stripped):
            flush_paragraph()
            items = []
            while index < len(lines) and _ORDERED.match(lines[index].strip()):
                items.append(_ORDERED.sub("", lines[index].strip()))
                index += 1
            rendered = "".join(f"<li>{_inline(_escape(item))}</li>" for item in items)
            blocks.append(f"<ol>{rendered}</ol>")
            continue

        paragraph.append(raw)
        index += 1

    flush_paragraph()
    return "\n".join(blocks)
