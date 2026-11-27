"""Turn the text of a PO (from the PDF text layer or from OCR) into fields.

Works on *layout* text: each line keeps its horizontal spacing, so 2+ spaces
separate columns. That lets one parser handle both templates we have seen:

* "Label : value" on one line   (samples 1-3:  PO Number : PO-2026-001)
* a boxed grid, labels on one line and values on the next
                                (sample 4:     Purchase Order No. / PO-2026-005)

The parser never invents values: anything it cannot find is left empty and
reported, and every value still goes through checks.py.
"""
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from app.checks import LineData, POData
from app.normalize import DATE_PATTERN, normalize_po_number, parse_amount, parse_date

PO_LABEL = re.compile(
    r"(?i)\b(?:purchase\s*order\s*(?:no|number|num|#)\.?|p\.?\s*o\.?\s*(?:number|no\.?|num|#)|order\s*(?:no|number|#)\.?|po\s*#)"
)
DATE_LABEL = re.compile(r"(?i)\b(?:p\.?\s*o\.?\s*date|order\s*date|date\s*of\s*order|date)\b")
VENDOR_LABEL = re.compile(r"(?i)\b(?:vendor|supplier|seller)(?:\s*(?:name|details))?\b")
TOTAL_LABELS: List[Tuple[int, re.Pattern]] = [
    (4, re.compile(r"(?i)\bgrand\s*total\b")),
    (3, re.compile(r"(?i)\b(?:po|p\.o\.|order)\s*total\b")),
    (2, re.compile(r"(?i)\b(?:total\s*(?:amount|value|payable)|net\s*(?:total|amount))\b")),
    (1, re.compile(r"(?i)(?<!sub)(?<!sub\s)\btotal\b")),
]
MONEY_TOKEN = re.compile(r"(?i)(?:₹|\brs\.?|\binr)?\s*\d[\d,]*(?:\.\d{1,2})?")
CURRENCY_BEFORE_NUMBER = re.compile(r"(?i)(?:₹|\binr\b|\brs\b\.?)\s*(?=\d)")
SKU = re.compile(r"^[A-Z]{1,6}[-/]?[A-Z]*\d[\w\-/.]*$")
PO_FALLBACK = re.compile(r"(?i)\bP\.?O\.?\s*[-/#:]?\s*\d{2,}[-/]?\d*[-/]?\d*\b")
CELL_SPLIT = re.compile(r"\s{2,}")


@dataclass
class ParseResult:
    data: POData
    notes: List[str] = field(default_factory=list)  # what could not be found


def parse_po_text(text: str) -> ParseResult:
    lines = [_clean_line(l) for l in text.splitlines()]
    lines = [l for l in lines if l.strip()]
    notes: List[str] = []

    header_idx, total_idx = _table_bounds(lines)
    head = lines[:header_idx] if header_idx is not None else lines

    po_number = _find_po_number(head) or _find_po_number(lines)
    po_date = _find_date(head)
    vendor = _find_vendor(head)
    total = _find_total(lines, start=header_idx or 0)
    items = _find_lines(lines, header_idx, total_idx)

    if not po_number:
        notes.append("PO number not found")
    if not po_date:
        notes.append("PO date not found")
    if not vendor:
        notes.append("Vendor not found")
    if total is None:
        notes.append("PO total not found")
    if not items:
        notes.append("No line items found")

    return ParseResult(
        data=POData(
            po_number=normalize_po_number(po_number),
            po_date=po_date,
            vendor_name=vendor,
            document_total=total,
            lines=items,
        ),
        notes=notes,
    )


# ---------------- helpers ----------------

def _clean_line(line: str) -> str:
    # OCR reads table borders as '|' and dashes as em-dashes.
    line = line.replace("|", " ").replace("—", "-").replace("–", "-")
    return line.rstrip()


def _cells(line: str) -> List[Tuple[int, str]]:
    out, pos = [], 0
    for part in CELL_SPLIT.split(line):
        idx = line.find(part, pos)
        if part.strip():
            out.append((idx + (len(part) - len(part.lstrip())), part.strip()))
        pos = idx + len(part)
    return out


def _value_after_label(lines: List[str], i: int, m: re.Match) -> Optional[str]:
    """Value for a label found at lines[i][m.start():m.end()]."""
    rest = lines[i][m.end():]
    same_line = re.match(r"\s*[:#\-]\s*(\S.*?)(?=\s{2,}|$)", rest)
    if same_line:
        return same_line.group(1).strip()
    tight = re.match(r"\s(\S.*?)(?=\s{2,}|$)", rest)  # "PO No PO-1" with no colon
    if tight and re.search(r"\d", tight.group(1)):
        return tight.group(1).strip()
    # Grid layout: value sits on the next non-empty line, under the label.
    col = m.start()
    for nxt in lines[i + 1:i + 3]:
        cells = _cells(nxt)
        if not cells:
            continue
        start, cell = min(cells, key=lambda c: abs(c[0] - col))
        if abs(start - col) <= 15:
            return cell
        break
    return None


def _find_po_number(lines: List[str]) -> Optional[str]:
    for i, line in enumerate(lines):
        for m in PO_LABEL.finditer(line):
            val = _value_after_label(lines, i, m)
            if val:
                val = val.split()[0].strip(" :#.,")
                if re.search(r"\d", val) and len(val) <= 40:
                    return val
    for line in lines:
        m = PO_FALLBACK.search(line)
        if m:
            return re.sub(r"\s+", "", m.group(0))
    return None


def _find_date(lines: List[str]):
    for i, line in enumerate(lines):
        for m in DATE_LABEL.finditer(line):
            val = _value_after_label(lines, i, m)
            if val:
                dm = re.search(DATE_PATTERN, val, re.I)
                d = parse_date(dm.group(0)) if dm else None
                if d:
                    return d
    for line in lines:  # fallback: first date-looking text in the header
        dm = re.search(DATE_PATTERN, line, re.I)
        if dm and parse_date(dm.group(0)):
            return parse_date(dm.group(0))
    return None


def _find_vendor(lines: List[str]) -> Optional[str]:
    for i, line in enumerate(lines):
        for m in VENDOR_LABEL.finditer(line):
            val = _value_after_label(lines, i, m)
            if val and re.search(r"[A-Za-z]{2}", val) and not VENDOR_LABEL.fullmatch(val):
                return val.strip(" :")
    return None


def _find_total(lines: List[str], start: int = 0):
    best = None  # (priority, line index, amount)
    for i, line in enumerate(lines):
        if i < start or re.search(r"(?i)\bqty\b|\bquantity\b", line):
            continue
        for prio, pat in TOTAL_LABELS:
            m = pat.search(line)
            if not m or re.search(r"(?i)sub\s*-?\s*total", line[max(0, m.start() - 4):m.end()]):
                continue
            amounts = [parse_amount(t.group(0)) for t in MONEY_TOKEN.finditer(line[m.end():])]
            amounts = [a for a in amounts if a is not None]
            if amounts and (best is None or (prio, i) > (best[0], best[1])):
                best = (prio, i, amounts[-1])
            break
    return best[2] if best else None


def _table_bounds(lines: List[str]):
    header = None
    for i, line in enumerate(lines):
        if re.search(r"(?i)\b(qty|quantity)\b", line) and re.search(r"(?i)\b(amount|total|rate|price)\b", line):
            header = i
            break
    if header is None:
        return None, None
    for j in range(header + 1, len(lines)):
        if any(p.search(lines[j]) for _, p in TOTAL_LABELS):
            return header, j
    return header, len(lines)


def _parse_row(line: str) -> Optional[LineData]:
    s = CURRENCY_BEFORE_NUMBER.sub("", line)
    tokens = s.split()
    if len(tokens) < 4:
        return None
    qty, price, amount = (parse_amount(t) for t in tokens[-3:])
    if qty is None or price is None or amount is None:
        return None
    rest = tokens[:-3]
    if len(rest) >= 2 and rest[0].isdigit() and SKU.match(rest[1]):
        rest = rest[1:]  # drop the "Sr." serial number column
    sku = rest[0] if rest and SKU.match(rest[0]) else None
    desc_tokens = rest[1:] if sku else rest
    if not desc_tokens and not sku:
        return None
    return LineData(
        sku=sku,
        description=" ".join(desc_tokens) or None,
        quantity=qty,
        unit_price=price,
        line_total=amount,
    )


def _find_lines(lines: List[str], header_idx, total_idx) -> List[LineData]:
    if header_idx is None:
        return []
    items: List[LineData] = []
    for line in lines[header_idx + 1:total_idx]:
        if re.fullmatch(r"[\s\-_=.]*", line):
            continue
        row = _parse_row(line)
        if row:
            items.append(row)
        elif items and not re.search(r"\d[\d,]*\.\d{2}", line):
            # A description that wrapped onto a second line.
            extra = " ".join(line.split())
            items[-1].description = f"{items[-1].description or ''} {extra}".strip()
    return items
