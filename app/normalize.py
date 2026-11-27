"""Parsing of messy money, quantity, date and PO-number strings.

Money is always returned as Decimal, never float.
"""
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional, Union

_CURRENCY = re.compile(r"(?i)^\s*(?:₹|rs\.?|inr)\s*")
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

PAISE = Decimal("0.01")


def parse_amount(value: Union[str, int, Decimal, None]) -> Optional[Decimal]:
    """'₹1,24,500.00', 'Rs. 124500', 'INR 1,24,500', '124,500' -> Decimal('124500').

    Accepts Indian (1,24,500) and Western (124,500) grouping. Returns None if
    the text is not a clean number (we never guess).
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):  # defensive: JSON numbers from API clients
        value = repr(value)
    s = str(value).strip()
    if not s:
        return None
    s = _CURRENCY.sub("", s)
    s = s.replace("₹", "").replace(" ", "").replace(" ", "")
    if s.endswith("/-"):
        s = s[:-2]
    if not re.fullmatch(r"-?\d{1,3}(?:,\d{2,3})*(?:\.\d+)?|-?\d+(?:\.\d+)?", s):
        return None
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None


def money(value: Optional[Decimal]) -> Optional[Decimal]:
    if value is None:
        return None
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


def parse_date(value: Optional[str]) -> Optional[date]:
    """Day-month-year in any of: 15-11-2026, 15/11/2026, 15.11.2026,
    15 Nov 2026, 15-Nov-2026, 15 November 2026. Also ISO 2026-11-15."""
    if not value:
        return None
    s = str(value).strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return _safe_date(y, mo, d)
    m = re.fullmatch(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{2,4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return _safe_date(_year(y), mo, d)
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[-/. ]+([A-Za-z]{3,9})\.?,?[-/. ]+(\d{2,4})", s)
    if m:
        mo = _MONTHS.get(m.group(2)[:3].lower())
        if mo:
            return _safe_date(_year(int(m.group(3))), mo, int(m.group(1)))
    return None


def _year(y: int) -> int:
    return y + 2000 if y < 100 else y


def _safe_date(y: int, mo: int, d: int) -> Optional[date]:
    try:
        return date(y, mo, d)
    except ValueError:
        return None


DATE_PATTERN = (
    r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    r"|\d{1,2}(?:st|nd|rd|th)?[ -](?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?[ -]\d{2,4}"
    r"|\d{4}-\d{2}-\d{2}"
)


def normalize_po_number(value: Optional[str]) -> Optional[str]:
    """Trim, uppercase and squeeze spaces so 'po-2026-001 ' and 'PO-2026-001'
    hit the same UNIQUE constraint."""
    if value is None:
        return None
    s = re.sub(r"\s+", "", str(value)).upper()
    return s or None


def fmt_date(d: Optional[date]) -> Optional[str]:
    return d.strftime("%d-%m-%Y") if d else None


def money_str(v: Optional[Decimal]) -> Optional[str]:
    """Decimals travel as strings in JSON so no client ever turns them into floats."""
    if v is None:
        return None
    return format(money(v), "f")


def qty_str(v: Optional[Decimal]) -> Optional[str]:
    if v is None:
        return None
    if v == v.to_integral_value():
        return str(int(v))
    return format(v.normalize(), "f")


def format_inr(v: Optional[Decimal]) -> str:
    """Decimal('124500') -> '₹1,24,500.00' (Indian digit grouping)."""
    if v is None:
        return "—"
    v = money(v)
    sign = "-" if v < 0 else ""
    whole, frac = format(abs(v), "f").split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}₹{whole}.{frac}"
