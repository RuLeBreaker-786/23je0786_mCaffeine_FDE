"""Get text out of an uploaded PDF and decide whether it can be trusted.

Order of attempts:
  1. Text layer (pdfplumber, layout mode). Fast and exact for digital PDFs.
  2. If the text layer is missing or garbled -> OCR (Tesseract via tesserocr),
     when OCR_ENABLED. Pages are rendered at 300 dpi, table rules are erased
     and dark banners inverted before recognition.
  3. If neither gives readable text -> "manual": the form is left empty and
     the user is told plainly that the PDF could not be read.

"Readable" is judged on *what the text says*, not how much there is
(see `assess_text`). Sample 4 has plenty of text in its layer, but it is
font-garbage like '×¸÷ ¿«°×¦¶', so it fails the check.
"""
import io
import logging
import re
import time
from dataclasses import dataclass, field
from typing import List, Optional

from app.config import settings
from app.pdf.parse import ParseResult, parse_po_text

log = logging.getLogger("app.pdf")

_OK_CHARS = re.compile(r"[A-Za-z0-9\s.,:;\-/()&#%₹'\"|_@+*=\[\]]")
_ANCHORS = re.compile(r"(?i)\b(total|order|qty|quantity|amount|vendor|supplier|purchase|price|rate)\b")
MAX_PAGES = 5


class PdfError(Exception):
    """The file is not a usable PDF (corrupt, encrypted, not a PDF)."""


@dataclass
class TextQuality:
    readable: bool
    ok_char_ratio: float
    wordlike_ratio: float
    has_anchor: bool
    chars: int

    def describe(self) -> str:
        return (f"chars={self.chars} ok_chars={self.ok_char_ratio:.2f} "
                f"wordlike={self.wordlike_ratio:.2f} anchors={self.has_anchor}")


@dataclass
class Extraction:
    method: str  # text_layer | ocr | manual
    parsed: Optional[ParseResult]
    note: str
    quality: Optional[TextQuality] = None
    warnings: List[str] = field(default_factory=list)


def assess_text(text: str) -> TextQuality:
    body = re.sub(r"\s+", "", text)
    chars = len(body)
    if chars == 0:
        return TextQuality(False, 0.0, 0.0, False, 0)
    ok = sum(1 for c in body if _OK_CHARS.match(c))
    ok_ratio = ok / chars
    words = [w for w in re.findall(r"\S+", text) if re.search(r"[A-Za-z]", w)]
    wordlike = [w for w in words if re.fullmatch(r"[A-Za-z][a-z]*\.?:?|[A-Z]{2,}\.?:?|[A-Za-z]+[-/][A-Za-z0-9]+", w.strip(",;()"))
                and (re.search(r"[aeiouyAEIOUY]", w) or w.isupper())]
    word_ratio = len(wordlike) / len(words) if words else 0.0
    anchor = bool(_ANCHORS.search(text))
    readable = chars >= 40 and ok_ratio >= 0.90 and word_ratio >= 0.5 and anchor
    return TextQuality(readable, ok_ratio, word_ratio, anchor, chars)


def text_layer(pdf_bytes: bytes) -> str:
    import pdfplumber

    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            pages = pdf.pages[:MAX_PAGES]
            return "\n".join((p.extract_text(layout=True) or "") for p in pages)
    except Exception as exc:  # pdfminer raises many different types
        msg = str(exc).lower()
        if "password" in msg or "encrypt" in msg:
            raise PdfError("This PDF is password-protected. Please upload an unlocked copy.") from exc
        raise PdfError("This file could not be opened as a PDF. It may be damaged.") from exc


def ocr_text(pdf_bytes: bytes) -> str:
    import numpy as np
    import pypdfium2 as pdfium
    import tesserocr
    from PIL import Image

    doc = pdfium.PdfDocument(pdf_bytes)
    out = []
    try:
        with tesserocr.PyTessBaseAPI(path=settings.tessdata_dir, lang="eng", psm=tesserocr.PSM.SINGLE_BLOCK) as api:
            api.SetVariable("preserve_interword_spaces", "1")
            for i in range(min(len(doc), MAX_PAGES)):
                img = doc[i].render(scale=300 / 72, grayscale=True).to_pil().convert("L")
                arr = _prepare_for_ocr(np.asarray(img).copy())
                api.SetImage(Image.fromarray(arr))
                out.append(api.GetUTF8Text())
    finally:
        doc.close()
    return "\n".join(out)


def _prepare_for_ocr(a):
    """Help Tesseract with printed forms:
    * invert dark banners (white text on black boxes) so the text is dark-on-white;
    * erase long horizontal/vertical rules (table borders), which otherwise
      get read as '|' or swallow nearby digits.
    """
    import numpy as np

    dark = a < 128
    h, w = a.shape
    for y in np.where(dark.mean(axis=1) > 0.5)[0]:  # banner rows
        xs = np.where(dark[y])[0]
        x0, x1 = xs[0], xs[-1] + 1
        a[y, x0:x1] = 255 - a[y, x0:x1]
    dark = a < 160
    min_len = max(w, h) // 20
    rules = _long_runs(dark, min_len) | _long_runs(dark.T, min_len).T
    a[rules] = 255
    return a


def _long_runs(mask, min_len):
    import numpy as np

    out = np.zeros_like(mask)
    for i in np.where(mask.sum(axis=1) >= min_len)[0]:
        row = mask[i].astype(np.int8)
        edges = np.diff(np.concatenate(([0], row, [0])))
        starts, ends = np.where(edges == 1)[0], np.where(edges == -1)[0]
        for s, e in zip(starts, ends):
            if e - s >= min_len:
                out[i, s:e] = True
    return out


def extract(pdf_bytes: bytes) -> Extraction:
    t0 = time.monotonic()
    text = text_layer(pdf_bytes)
    q = assess_text(text)
    log.info("text layer assessed: %s readable=%s", q.describe(), q.readable)
    if q.readable:
        parsed = parse_po_text(text)
        return Extraction("text_layer", parsed, "Read from the PDF's text layer.", q)

    reason = "has no text layer (looks like a scan)" if q.chars < 40 else "has a garbled text layer"
    if settings.ocr_enabled:
        try:
            ocr = ocr_text(pdf_bytes)
            oq = assess_text(ocr)
            log.info("ocr done in %.1fs: %s readable=%s", time.monotonic() - t0, oq.describe(), oq.readable)
            if oq.readable:
                parsed = parse_po_text(ocr)
                return Extraction(
                    "ocr",
                    parsed,
                    f"This PDF {reason}, so it was read with OCR. OCR can misread characters: "
                    "check every value against the PDF before submitting.",
                    oq,
                )
        except Exception:
            log.exception("OCR failed; falling back to manual entry")
    return Extraction(
        "manual",
        None,
        f"This PDF {reason} and could not be read automatically. "
        "Please type the details from the PDF into the form.",
        q,
    )
