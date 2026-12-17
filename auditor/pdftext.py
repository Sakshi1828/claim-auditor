"""Turn a PDF report into plain text the auditor can read.

    from auditor.pdftext import pdf_to_text
    text, info = pdf_to_text(pdf_bytes)

Only the text layer is read (with pypdf). Scanned PDFs (pictures of pages) have no text layer and are refused with a
clear message: there is no OCR. The cleanup is deliberately light, so the claims keep their exact words:
  - text is read in the PDF's own order, so two-column pages come out column by column
  - a gap between lines larger than the usual line spacing starts a new paragraph; larger type is a heading
  - lines inside a paragraph are joined, also across a column or page break when the sentence hasn't ended
  - words split across lines with a hyphen are joined ("sub-" + "type" -> "subtype"); real hyphens stay ("ER-positive")
  - bare page numbers and running headers/footers repeated on most pages are dropped
  - everything after a "References" / "Bibliography" heading is dropped (citations are not claims)
"""
from __future__ import annotations

import io
import re
import statistics
from collections import Counter

MAX_PAGES = 200
REFS = re.compile(r"^\s*(\d+\.?\s*)?(references|bibliography|literature cited|works cited)\s*:?\s*$", re.I)
PAGE_NO = re.compile(r"^\s*(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?\s*$", re.I)
END = re.compile(r"[.!?:;)\]\"”]\s*$")
BREAK = "\x00para"          # marks a paragraph break between lines
FLOW = "\x00flow"           # marks a column / page jump: a break only if the sentence ended
HEAD = "\x00head"           # prefix: this line is set in larger type (a title or heading)


class PdfError(ValueError):
    """A PDF that can't be read, with a message meant for the person who uploaded it."""


def _reader(data: bytes):
    try:
        from pypdf import PdfReader
    except ImportError as e:     # the rest of the tool works without it
        raise PdfError("Reading PDFs needs the pypdf package: run  pip install pypdf  (it is in requirements.txt).") from e
    if not data.startswith(b"%PDF"):
        raise PdfError("This file is not a PDF.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as e:
                raise PdfError("This PDF is password-protected. Remove the password and try again.") from e
        n = len(reader.pages)
    except PdfError:
        raise
    except Exception as e:
        raise PdfError(f"This PDF could not be read ({type(e).__name__}). Try exporting it again, or paste its text.") from e
    if n > MAX_PAGES:
        raise PdfError(f"This PDF has {n} pages; the limit is {MAX_PAGES}.")
    return reader


def _page_lines(page) -> list[tuple[str, float, float]]:
    """(text, y, font size) for each line of a page, in the PDF's own reading order."""
    chunks: list[tuple[str, float, float]] = []

    def visit(text, cm, tm, font, size):
        if not text or not text.strip("\n"):
            if text and "\n" in text:
                chunks.append(("\n", 0, 0))
            return
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        scale = (abs(tm[3] * cm[3]) or abs(tm[0] * cm[0]) or 1)
        chunks.append((text, y, (size or 0) * scale))

    try:
        page.extract_text(visitor_text=visit)
    except Exception:
        chunks = []
    lines: list[list] = []          # [text, y, size]
    for text, y, size in chunks:
        for k, part in enumerate(text.split("\n")):
            new = k > 0 or not lines or (size and abs(lines[-1][1] - y) > max(1.0, 0.3 * size)) or text == "\n"
            if text == "\n":
                if lines and lines[-1][0].strip():
                    lines.append(["", lines[-1][1], lines[-1][2]])
                break
            if new and (not lines or lines[-1][0].strip()):
                lines.append([part, y, size])
            elif new:
                lines[-1] = [part, y, size]
            else:
                lines[-1][0] += part
                lines[-1][2] = max(lines[-1][2], size)
    out = [(t.rstrip(), y, s) for t, y, s in lines if t.strip()]
    if not out:      # no positions: fall back to plain text order without layout hints
        plain = page.extract_text() or ""
        out = [(l, 0.0, 0.0) for l in plain.split("\n") if l.strip()]
    return out


def _with_breaks(lines: list[tuple[str, float, float]]) -> list[str]:
    """Insert BREAK where the gap to the next line is clearly larger than normal, FLOW where the text jumps up."""
    gaps = [lines[i][1] - lines[i + 1][1] for i in range(len(lines) - 1)]
    # the usual line spacing is the smallest gap that keeps coming back (not the median: in a report of short
    # paragraphs, most gaps ARE paragraph gaps)
    seen = Counter(round(g * 2) / 2 for g in gaps if g > 0.5)
    common = [g for g, n in seen.items() if n >= max(2, len(gaps) // 10)]
    usual = min(common) if common else (statistics.median([g for g in gaps if g > 0.5]) if seen else 0)
    sizes = [s for _, _, s in lines if s]
    body = statistics.median(sizes) if sizes else 0
    out: list[str] = []
    for i, (text, y, size) in enumerate(lines):
        is_head = bool(body and size > body * 1.12 and len(text) <= 120)
        out.append(HEAD + text if is_head else text)
        if i < len(gaps) and usual:
            if gaps[i] < -usual:                      # moved up the page: the next column
                out.append(FLOW)
            elif gaps[i] > usual * 1.45 and not (body and size > body * 1.12 and lines[i + 1][2] == size
                                                  and gaps[i] < size * 1.6):   # a heading wrapped onto 2 lines
                out.append(BREAK)
    return out


def _is_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 80 or END.search(s):
        return False
    words = s.split()
    return len(words) <= 10 and (s.isupper() or re.match(r"^(\d+(\.\d+)*\.?\s+)?[A-Z]", s) is not None) and \
        sum(w[:1].isupper() for w in words if w[:1].isalpha()) >= max(1, len(words) // 2)


# second halves that are usually a real hyphenated word in this field ("basal-like", "ER-positive", "HER2-enriched")
COMPOUND = {"like", "positive", "negative", "enriched", "free", "related", "based", "specific", "level", "wide", "term",
            "year", "years", "month", "months", "day", "stage", "grade", "alpha", "beta", "gamma", "type", "cell",
            "derived", "dependent", "associated", "induced", "mediated", "regulated", "treated", "naive", "risk", "up",
            "only", "scale", "fold", "sided", "tailed", "point", "value", "values", "matched", "adjusted", "specific"}
def _join(cur: str, line: str, vocab: frozenset = frozenset()) -> str:
    m = re.search(r"([A-Za-z]+)-$", cur)
    if m and line[:1].islower():
        first, second = m.group(1), re.match(r"[A-Za-z]+", line).group(0) if re.match(r"[A-Za-z]+", line) else ""
        joined, hyphened = (first + second).lower(), f"{first}-{second}".lower()
        # a hyphen at the end of a line is ambiguous: let the rest of the document decide, then common compounds
        if hyphened in vocab and joined not in vocab:
            return cur + line
        if joined in vocab and hyphened not in vocab:
            return cur[:-1] + line
        if second.lower() in COMPOUND or first[:1].isupper() and first[1:2].isupper():
            return cur + line                            # "basal-" + "like", "ER-" + "positive"
        return cur[:-1] + line                          # typesetting broke a word: "contin-" + "ued"
    if re.search(r"[A-Z0-9]-$", cur) and line[:1].isalnum():
        return cur + line                               # a real hyphen that fell at the line end: "HER2-" + "positive"
    return cur + " " + line


def _paragraphs(items: list[str], vocab: frozenset = frozenset()) -> list[str]:
    paras, cur, head = [], "", False
    for it in items + [BREAK]:
        is_head = it.startswith(HEAD)
        if it not in (BREAK, FLOW) and is_head != head:          # type size changed: heading starts or ends
            if cur:
                paras.append("# " + cur if head else cur)
            cur, head = "", is_head
        if is_head:
            it = it[len(HEAD):]
        if it == FLOW:
            if cur and (END.search(cur) or head):
                paras.append("# " + cur if head else cur)
                cur, head = "", False
            continue
        if it == BREAK:
            if cur:
                paras.append("# " + cur if head else cur)
            cur, head = "", False
            continue
        line = it.strip()
        if not cur and not head and paras and not paras[-1].startswith("# ") and not END.search(paras[-1]) \
                and not _is_heading(paras[-1]) and line[:1].islower():
            cur = _join(paras.pop(), line, vocab)              # a sentence cut by a gap (e.g. a figure) carries on
            continue
        cur = _join(cur, line, vocab) if cur else line
    return [p for p in paras if p.strip()]


def pdf_to_text(data: bytes) -> tuple[str, dict]:
    reader = _reader(data)
    pages = [_page_lines(p) for p in reader.pages]
    # running headers/footers: the same short line on more than half the pages (only checked when there are 3+ pages)
    repeated = set()
    if len(pages) >= 3:
        seen = Counter(t.strip() for lines in pages for t in {l[0] for l in lines} if len(t.strip()) <= 80)
        repeated = {t for t, n in seen.items() if n > len(pages) / 2}
    items: list[str] = []
    dropped_refs = False
    for lines in pages:
        kept = []
        for t, y, s in lines:
            if REFS.match(t):
                dropped_refs = True
                break
            if PAGE_NO.match(t) or t.strip() in repeated:
                continue
            kept.append((t, y, s))
        items += _with_breaks(kept) + [FLOW]
        if dropped_refs:
            break
    # every word in the document, so a hyphen at a line end can be settled by how the word is written elsewhere
    vocab = frozenset(w.lower() for it in items for w in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*", it.replace(HEAD, "")))
    paras = _paragraphs(items, vocab)
    text = "\n\n".join(paras).strip()
    chars = len(re.sub(r"\s", "", text))
    if chars < 40:
        raise PdfError("No readable text was found in this PDF. It is probably a scan (pictures of pages); "
                       "this tool does not do OCR. Paste the text instead, or export the PDF with a text layer.")
    info = {"pages": len(pages), "paragraphs": len(paras), "characters": chars,
            "references_dropped": dropped_refs, "repeated_lines_dropped": sorted(repeated)}
    return text + "\n", info


def read_report(path) -> str:
    """Read a report file for the command line: .pdf through pdf_to_text, anything else as UTF-8 text."""
    import pathlib
    p = pathlib.Path(path)
    if p.suffix.lower() == ".pdf":
        return pdf_to_text(p.read_bytes())[0]
    return p.read_text(encoding="utf-8")
