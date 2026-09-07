"""Export a KIO document as Markdown, HTML or PDF (FR-E3, ADR-0008).

WeasyPrint is the preferred engine and is used whenever its native libraries are present.
Where they are not (Windows developer machines, slim containers) KIO falls back to a
pure-Python renderer so the feature never silently disappears. Both produce a real PDF; the
active engine is reported by `/healthz` and on every export response.
"""

from __future__ import annotations

import html as html_lib
import logging
import re
from functools import lru_cache
from typing import Any, Protocol

log = logging.getLogger(__name__)

PRINT_CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: "DejaVu Sans", "Segoe UI", Helvetica, Arial, sans-serif; font-size: 10.5pt;
       line-height: 1.55; color: #16161a; }
h1 { font-size: 20pt; margin: 0 0 4pt; letter-spacing: -0.2pt; }
h2 { font-size: 13pt; margin: 16pt 0 4pt; border-bottom: 0.6pt solid #d8d8de; padding-bottom: 3pt; }
h3 { font-size: 11pt; margin: 12pt 0 3pt; }
p, li { margin: 0 0 6pt; }
code { font-family: "DejaVu Sans Mono", Consolas, monospace; font-size: 9pt;
       background: #f2f2f5; padding: 0.5pt 2pt; border-radius: 2pt; }
pre { background: #f7f7f9; border: 0.6pt solid #e2e2e8; border-radius: 3pt; padding: 6pt;
      font-size: 8.5pt; white-space: pre-wrap; }
pre code { background: none; padding: 0; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 9.5pt; }
th, td { border: 0.6pt solid #dcdce2; padding: 3.5pt 5pt; text-align: left; vertical-align: top; }
th { background: #f2f2f5; font-weight: 600; }
blockquote { margin: 6pt 0; padding: 5pt 8pt; border-left: 2pt solid #30a46c; background: #f3faf6;
             color: #333; }
hr { border: none; border-top: 0.6pt solid #dcdce2; margin: 12pt 0; }
a { color: #1f6f4a; text-decoration: none; }
.kio-footer { margin-top: 14pt; font-size: 8pt; color: #6b6b76; }
"""


# ---- markdown -> html ---------------------------------------------------------------------


def _inline(text: str) -> str:
    out = html_lib.escape(text, quote=False)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<![\w*])_([^_]+)_(?![\w*])", r"<em>\1</em>", out)
    out = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', out)
    return out


def markdown_to_html_body(md: str) -> str:
    """Small, dependency-free renderer for the Markdown subset KIO itself produces:
    headings, paragraphs, lists, fenced code, pipe tables, block quotes and rules."""
    lines = md.split("\n")
    out: list[str] = []
    i = 0
    in_list = False

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            close_list()
            i += 1
            block: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + html_lib.escape("\n".join(block)) + "</code></pre>")
            continue
        if (
            stripped.startswith("|")
            and i + 1 < len(lines)
            and set(lines[i + 1].strip()) <= set("|-: ")
        ):
            close_list()
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append(
                "<table><thead><tr>"
                + "".join(f"<th>{_inline(h)}</th>" for h in headers)
                + "</tr></thead><tbody>"
            )
            for row in rows:
                cells = (row + [""] * len(headers))[: len(headers)]
                out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in cells) + "</tr>")
            out.append("</tbody></table>")
            continue
        if not stripped:
            close_list()
            i += 1
            continue
        if stripped.startswith("#"):
            close_list()
            level = len(stripped) - len(stripped.lstrip("#"))
            out.append(f"<h{min(level, 4)}>{_inline(stripped[level:].strip())}</h{min(level, 4)}>")
        elif stripped.startswith(">"):
            close_list()
            out.append(f"<blockquote>{_inline(stripped.lstrip('> ').strip())}</blockquote>")
        elif stripped in ("---", "***", "___"):
            close_list()
            out.append("<hr />")
        elif stripped.startswith(("- ", "* ")):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(stripped[2:])}</li>")
        else:
            close_list()
            out.append(f"<p>{_inline(stripped)}</p>")
        i += 1
    close_list()
    return "\n".join(out)


def markdown_to_html(md: str, title: str) -> str:
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8" />\n'
        f"<title>{html_lib.escape(title)}</title>\n<style>{PRINT_CSS}</style>\n</head>\n<body>\n"
        f"{markdown_to_html_body(md)}\n</body>\n</html>\n"
    )


# ---- html/markdown -> pdf ------------------------------------------------------------------


class PdfRenderer(Protocol):
    name: str

    def render(self, markdown: str, title: str) -> bytes: ...


class WeasyPrintRenderer:
    """FR-E3's named engine. Constructing it imports the native libraries, so a host without
    pango/cairo fails here and selection falls through to the pure-Python renderer."""

    name = "weasyprint"

    def __init__(self) -> None:
        from weasyprint import HTML

        self._html = HTML

    def render(self, markdown: str, title: str) -> bytes:
        pdf = self._html(string=markdown_to_html(markdown, title)).write_pdf()
        return bytes(pdf or b"")


class Fpdf2Renderer:
    """Pure-Python fallback: no system libraries, works on every free-tier host."""

    name = "fpdf2"

    _TRANSLIT = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2026": "...",
        "\u00b7": "-",
        "\u2192": "->",
        "\u00d7": "x",
        "\u2713": "OK",
        "\u2717": "X",
        "\u2011": "-",
        "\u00a0": " ",
    }

    def _safe(self, text: str) -> str:
        for bad, good in self._TRANSLIT.items():
            text = text.replace(bad, good)
        return text.encode("latin-1", "replace").decode("latin-1")

    def render(self, markdown: str, title: str) -> bytes:
        from fpdf import FPDF

        pdf = FPDF(orientation="P", unit="mm", format="A4")
        pdf.set_auto_page_break(auto=True, margin=16)
        pdf.set_margins(16, 16, 16)
        pdf.add_page()
        pdf.set_title(self._safe(title))
        width = pdf.w - 32

        def text_block(txt: str, size: float, style: str = "", gap: float = 1.5) -> None:
            pdf.set_font("Helvetica", style, size)
            pdf.multi_cell(width, size * 0.52, self._safe(txt))
            pdf.ln(gap)

        i = 0
        lines = markdown.split("\n")
        while i < len(lines):
            raw = lines[i]
            line = raw.strip()
            if line.startswith("```"):
                i += 1
                block: list[str] = []
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    block.append(lines[i])
                    i += 1
                i += 1
                pdf.set_font("Courier", "", 8)
                pdf.set_fill_color(245, 245, 248)
                for b in block:
                    pdf.cell(
                        width,
                        4,
                        self._safe(b[:110]),
                        border=0,
                        new_x="LMARGIN",
                        new_y="NEXT",
                        fill=True,
                    )
                pdf.ln(2)
                continue
            if not line:
                i += 1
                continue
            if line.startswith("|"):
                cells = [c.strip() for c in line.strip("|").split("|")]
                if set(line) <= set("|-: "):
                    i += 1
                    continue
                col = width / max(len(cells), 1)
                pdf.set_font("Helvetica", "", 8)
                for c in cells:
                    pdf.cell(col, 5, self._safe(re.sub(r"[`*]", "", c))[:38], border=1)
                pdf.ln(5)
                i += 1
                continue
            plain = re.sub(r"[`*]", "", line)
            if line.startswith("#"):
                level = len(line) - len(line.lstrip("#"))
                text_block(plain.lstrip("# "), 16 - min(level, 4) * 2.2, "B", 2.5)
            elif line in ("---", "***"):
                pdf.ln(2)
            elif line.startswith(">"):
                text_block(plain.lstrip("> "), 9, "I")
            elif line.startswith(("- ", "* ")):
                text_block("  - " + plain[2:], 9.5)
            else:
                text_block(plain, 9.5)
            i += 1
        return bytes(pdf.output())


PROBE_MARKDOWN = "# probe\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nbody\n"


def _works(renderer: PdfRenderer) -> bool:
    """Prove the engine end to end. WeasyPrint imports on hosts whose native libraries are only
    partially present, and then fails at render time - a user must never discover that."""
    try:
        return renderer.render(PROBE_MARKDOWN, "probe").startswith(b"%PDF-")
    except Exception as exc:
        log.info("%s cannot render on this host (%s)", renderer.name, type(exc).__name__)
        return False


@lru_cache(maxsize=1)
def select_renderer() -> PdfRenderer | None:
    """WeasyPrint when it can actually produce a PDF here, else fpdf2, else none."""
    for build in (WeasyPrintRenderer, Fpdf2Renderer):
        try:
            renderer: PdfRenderer = build()
        except Exception as exc:  # ImportError, or OSError when GTK/pango is missing
            log.info("%s unavailable (%s)", build.__name__, type(exc).__name__)
            continue
        if _works(renderer):
            return renderer
    log.warning("no PDF renderer available on this worker")
    return None


def renderer_name() -> str:
    r = select_renderer()
    return r.name if r else "unavailable"


def export(markdown: str, title: str, fmt: str) -> tuple[bytes, str, str]:
    """Returns (payload, media type, file extension) for md | html | pdf."""
    if fmt == "md":
        return markdown.encode("utf-8"), "text/markdown; charset=utf-8", "md"
    if fmt == "html":
        return markdown_to_html(markdown, title).encode("utf-8"), "text/html; charset=utf-8", "html"
    from app.core.errors import DependencyUnavailable

    renderer = select_renderer()
    if renderer is not None:
        try:
            return renderer.render(markdown, title), "application/pdf", "pdf"
        except Exception as exc:
            log.warning(
                "%s failed on this document (%s); retrying with the fallback",
                renderer.name,
                type(exc).__name__,
            )
            if not isinstance(renderer, Fpdf2Renderer):
                try:
                    return Fpdf2Renderer().render(markdown, title), "application/pdf", "pdf"
                except Exception:
                    log.exception("fallback PDF renderer failed too")
    raise DependencyUnavailable(
        "PDF rendering is not available on this worker - export Markdown or HTML instead",
        details={"dependency": "pdf"},
    )


def slugify(text: str, fallback: str = "kio") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug or fallback)[:60]


def to_json(value: Any) -> Any:  # pragma: no cover - tiny helper kept for symmetry
    return value
