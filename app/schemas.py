"""Request bodies, input coercion and response shapes."""
from datetime import timezone
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.checks import LineData, POData, run_checks
from app.errors import ApiError
from app.models import PurchaseOrder, User
from app.normalize import fmt_date, money_str, normalize_po_number, parse_amount, parse_date, qty_str
from app.permissions import allowed_actions

Num = Union[str, int, float, None]


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class LineIn(BaseModel):
    sku: Optional[str] = Field(default=None, max_length=64)
    description: Optional[str] = Field(default=None, max_length=2000)
    quantity: Num = None
    unit_price: Num = None
    line_total: Num = None


class POIn(BaseModel):
    po_number: Optional[str] = Field(default=None, max_length=64)
    po_date: Optional[str] = Field(default=None, max_length=40)
    vendor_name: Optional[str] = Field(default=None, max_length=200)
    document_total: Num = None
    lines: List[LineIn] = Field(default_factory=list, max_length=500)


class DecisionIn(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=2000)
    remark: Optional[str] = Field(default=None, max_length=2000)


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def coerce_po_input(body: POIn) -> POData:
    """Turn form strings into typed values. Unparseable input is refused with
    422 and the exact fields, so nothing half-valid is ever stored."""
    errs: List[Dict[str, str]] = []

    def num(value: Num, field: str, label: str):
        if _blank(value):
            return None
        out = parse_amount(value)  # type: ignore[arg-type]
        if out is None:
            errs.append({"field": field, "code": "invalid_number", "message": f"{label}: '{value}' is not a valid number."})
        return out

    po_date = None
    if not _blank(body.po_date):
        po_date = parse_date(body.po_date)
        if po_date is None:
            errs.append({"field": "po_date", "code": "invalid_date",
                         "message": f"'{body.po_date}' is not a valid date. Use DD-MM-YYYY."})
    data = POData(
        po_number=normalize_po_number(body.po_number),
        po_date=po_date,
        vendor_name=(body.vendor_name or "").strip() or None,
        document_total=num(body.document_total, "document_total", "PO total"),
    )
    for i, ln in enumerate(body.lines):
        if all(_blank(v) for v in (ln.sku, ln.description, ln.quantity, ln.unit_price, ln.line_total)):
            continue  # ignore completely empty rows from the form
        data.lines.append(LineData(
            sku=(ln.sku or "").strip() or None,
            description=(ln.description or "").strip() or None,
            quantity=num(ln.quantity, f"lines.{i}.quantity", f"Line {i + 1} quantity"),
            unit_price=num(ln.unit_price, f"lines.{i}.unit_price", f"Line {i + 1} unit price"),
            line_total=num(ln.line_total, f"lines.{i}.line_total", f"Line {i + 1} line total"),
        ))
    if errs:
        raise ApiError(422, "invalid_input", "Some values could not be read. Please correct the highlighted fields.", errs)
    return data


def po_to_data(po: PurchaseOrder) -> POData:
    return POData(
        po_number=po.po_number,
        po_date=po.po_date,
        vendor_name=po.vendor_name,
        document_total=po.document_total,
        lines=[LineData(l.sku, l.description, l.quantity, l.unit_price, l.line_total) for l in po.lines],
    )


def user_out(u: User) -> Dict[str, Any]:
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "roles": u.roles}


def po_summary(po: PurchaseOrder) -> Dict[str, Any]:
    return {
        "id": po.id,
        "po_number": po.po_number,
        "po_date": po.po_date.isoformat() if po.po_date else None,
        "po_date_display": fmt_date(po.po_date),
        "vendor_name": po.vendor_name,
        "document_total": money_str(po.document_total),
        "status": po.status,
        "creator": po.creator.display_name,
        "extraction_method": po.extraction_method,
        "updated_at": iso_utc(po.updated_at),
    }


def po_detail(po: PurchaseOrder, user: User, db: Session) -> Dict[str, Any]:
    checks = run_checks(po_to_data(po), db, po.id)
    out = po_summary(po)
    out.update({
        "creator_id": po.creator_id,
        "is_mine": po.creator_id == user.id,
        "extraction_note": po.extraction_note,
        "has_pdf": bool(po.pdf_key),
        "pdf_filename": po.pdf_filename,
        "rejection_reason": po.rejection_reason,
        "lines": [
            {
                "sku": l.sku,
                "description": l.description,
                "quantity": qty_str(l.quantity),
                "unit_price": money_str(l.unit_price),
                "line_total": money_str(l.line_total),
            }
            for l in po.lines
        ],
        "calculated_total": checks["calculated_total"],
        "totals_match": checks["totals_match"],
        "checks": checks,
        "history": [
            {
                "action": a.action,
                "by": a.actor.display_name,
                "by_username": a.actor.username,
                "from_status": a.from_status,
                "to_status": a.to_status,
                "remark": a.remark,
                "at": iso_utc(a.created_at),
            }
            for a in po.actions
        ],
        "can": allowed_actions(user, po),
    })
    return out


def iso_utc(dt) -> Optional[str]:
    """SQLite returns naive UTC timestamps; Postgres returns aware ones."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()
