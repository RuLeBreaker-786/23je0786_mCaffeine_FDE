"""PO checks. Run on the server after extraction, after every save, and again
on submit (whatever the browser sent). Any error blocks submit.

Field names in results match the form: po_number, po_date, vendor_name,
document_total, lines.<i>.<column>.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.normalize import format_inr, money, money_str

TOLERANCE = Decimal("1.00")  # ₹1, per the brief


@dataclass
class LineData:
    sku: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    line_total: Optional[Decimal] = None


@dataclass
class POData:
    po_number: Optional[str] = None
    po_date: Optional[date] = None
    vendor_name: Optional[str] = None
    document_total: Optional[Decimal] = None
    lines: List[LineData] = field(default_factory=list)


def run_checks(data: POData, db: Optional[Session] = None, po_id: Optional[int] = None) -> Dict[str, Any]:
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    def err(f: str, code: str, msg: str) -> None:
        errors.append({"field": f, "code": code, "message": msg})

    # 1. Required header fields
    if not data.po_number:
        err("po_number", "required", "PO number is required.")
    if not data.po_date:
        err("po_date", "required", "PO date is required.")
    if not (data.vendor_name or "").strip():
        err("vendor_name", "required", "Vendor name is required.")
    if data.document_total is None:
        err("document_total", "required", "PO total is required.")
    elif data.document_total <= 0:
        err("document_total", "not_positive", "PO total must be greater than zero.")

    # 2 + 3. Valid numbers and line maths
    calculated = Decimal("0")
    for i, ln in enumerate(data.lines):
        p = f"lines.{i}"
        if not (ln.sku or "").strip() and not (ln.description or "").strip():
            err(f"{p}.description", "required", f"Line {i + 1}: SKU or description is required.")
        q, u, t = ln.quantity, ln.unit_price, ln.line_total
        if q is None:
            err(f"{p}.quantity", "required", f"Line {i + 1}: quantity is required.")
        elif q <= 0:
            err(f"{p}.quantity", "not_positive", f"Line {i + 1}: quantity must be positive.")
        if u is None:
            err(f"{p}.unit_price", "required", f"Line {i + 1}: unit price is required.")
        elif u <= 0:
            err(f"{p}.unit_price", "not_positive", f"Line {i + 1}: unit price must be positive.")
        if t is None:
            err(f"{p}.line_total", "required", f"Line {i + 1}: line total is required.")
        elif t < 0:
            err(f"{p}.line_total", "not_positive", f"Line {i + 1}: line total cannot be negative.")
        if q is not None and u is not None and t is not None:
            expected = money(q * u)
            if abs(expected - t) > TOLERANCE:
                err(
                    f"{p}.line_total",
                    "line_math",
                    f"Line {i + 1}: {fmt_qty(q)} × {format_inr(u)} = {format_inr(expected)}, "
                    f"but the line total says {format_inr(t)}.",
                )
        if t is not None:
            calculated += t
        elif q is not None and u is not None:
            calculated += money(q * u)

    # 4. PO maths
    lines_checked = bool(data.lines)
    totals_match: Optional[bool] = None
    calculated_total: Optional[Decimal] = money(calculated) if lines_checked else None
    if not lines_checked:
        warnings.append({
            "field": "lines",
            "code": "lines_not_checked",
            "message": "Line items not checked: this PO has no line items, so the total could not be verified.",
        })
    elif data.document_total is not None:
        totals_match = abs(calculated_total - data.document_total) <= TOLERANCE
        if not totals_match:
            err(
                "document_total",
                "po_math",
                f"Line items add up to {format_inr(calculated_total)}, "
                f"but the PO total says {format_inr(data.document_total)}.",
            )

    # 5. Duplicates (friendly early warning; the UNIQUE constraint is the real guard)
    if db is not None and data.po_number:
        from app.models import PurchaseOrder

        q = select(PurchaseOrder.id).where(PurchaseOrder.po_number == data.po_number)
        if po_id is not None:
            q = q.where(PurchaseOrder.id != po_id)
        if db.execute(q).first():
            err("po_number", "duplicate", duplicate_message(data.po_number))

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "calculated_total": money_str(calculated_total),
        "totals_match": totals_match,
        "lines_checked": lines_checked,
    }


def duplicate_message(po_number: str) -> str:
    # Deliberately says nothing about whose PO it is or what it contains.
    return f"PO number {po_number} already exists. A PO can only be entered once."


def fmt_qty(q: Decimal) -> str:
    return str(int(q)) if q == q.to_integral_value() else format(q.normalize(), "f")
