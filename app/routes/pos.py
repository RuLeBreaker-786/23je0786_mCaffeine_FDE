"""Purchase-order API.

Every route starts with `current_user` (401) and then calls the rules in
app/permissions.py before touching data. The UI never decides anything.
"""
import hashlib
import logging
import uuid
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import permissions as perm
from app.checks import POData, duplicate_message, run_checks
from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.models import LineItem, POAction, PurchaseOrder, User
from app.pdf.extract import PdfError, extract
from app.schemas import DecisionIn, POIn, coerce_po_input, po_detail, po_summary, po_to_data
from app.security import current_user
from app.storage import StorageError, get_storage

router = APIRouter(prefix="/api/pos", tags=["purchase orders"])
log = logging.getLogger("app.pos")


# ---------------- list / read ----------------

@router.get("")
def list_pos(
    scope: str = Query("all", pattern="^(all|mine|queue|decided)$"),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    q = perm.visible_pos_query(user, scope).order_by(PurchaseOrder.updated_at.desc(), PurchaseOrder.id.desc())
    return {"items": [po_summary(p) for p in db.execute(q.limit(500)).unique().scalars()]}


@router.get("/{po_id}")
def get_po(po_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    po = perm.get_po_for(db, user, po_id)
    return po_detail(po, user, db)


@router.get("/{po_id}/pdf")
def get_pdf(po_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    po = perm.get_po_for(db, user, po_id)  # same visibility rule as the PO itself
    if not po.pdf_key:
        raise ApiError(404, "no_pdf", "This PO has no PDF attached.")
    store = get_storage()
    try:
        url = store.signed_url(po.pdf_key)
        if url:
            return RedirectResponse(url, status_code=302)
        return Response(
            store.read(po.pdf_key),
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{po.pdf_filename or "po.pdf"}"'},
        )
    except (StorageError, FileNotFoundError):
        raise ApiError(503, "storage_unavailable", "The PDF could not be fetched right now. Please try again shortly.")


# ---------------- create ----------------

@router.post("/upload", status_code=201)
def upload_po(file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    perm.require_creator(user)
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise ApiError(413, "too_large", f"The file is larger than {settings.max_upload_bytes // (1024 * 1024)} MB.")
    if not data.startswith(b"%PDF-"):
        raise ApiError(400, "not_pdf", "Please upload a PDF file.")
    try:
        ex = extract(data)
    except PdfError as e:
        raise ApiError(400, "bad_pdf", str(e))

    parsed = ex.parsed.data if ex.parsed else POData()
    note = ex.note
    if ex.parsed and ex.parsed.notes:
        note += " Not found: " + ", ".join(ex.parsed.notes) + "."

    # Friendly duplicate message before we store anything.
    if parsed.po_number:
        _reject_duplicate(db, parsed.po_number)

    filename = (file.filename or "po.pdf")[-200:]
    po = PurchaseOrder(
        creator_id=user.id,
        status="DRAFT",
        extraction_method=ex.method,
        extraction_note=note,
        pdf_key=f"po/{uuid.uuid4().hex}.pdf",
        pdf_filename=filename,
        pdf_sha256=hashlib.sha256(data).hexdigest(),
    )
    _apply_data(po, parsed)
    db.add(po)
    try:
        db.flush()  # the UNIQUE constraint fires here if two uploads race
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "duplicate", duplicate_message(parsed.po_number or ""), [
            {"field": "po_number", "code": "duplicate", "message": duplicate_message(parsed.po_number or "")}])
    db.add(POAction(po_id=po.id, actor_id=user.id, action="CREATED", from_status=None, to_status="DRAFT",
                    remark=f"Uploaded {filename} (read by: {ex.method.replace('_', ' ')})"))
    try:
        get_storage().put(po.pdf_key, data)
    except Exception:
        db.rollback()
        log.exception("could not store PDF for upload by %s", user.username)
        raise ApiError(503, "storage_unavailable", "The PDF could not be saved right now. Nothing was created; please try again.")
    db.commit()
    log.info("po created id=%s number=%s method=%s by=%s", po.id, po.po_number, ex.method, user.username)
    db.refresh(po)
    return po_detail(po, user, db)


@router.post("", status_code=201)
def create_manual(body: POIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Create a PO by typing it in (no PDF)."""
    perm.require_creator(user)
    data = coerce_po_input(body)
    if data.po_number:
        _reject_duplicate(db, data.po_number)
    po = PurchaseOrder(creator_id=user.id, status="DRAFT", extraction_method="manual",
                       extraction_note="Entered by hand.")
    _apply_data(po, data)
    db.add(po)
    _flush_or_duplicate(db, data.po_number)
    db.add(POAction(po_id=po.id, actor_id=user.id, action="CREATED", to_status="DRAFT", remark="Entered by hand"))
    db.commit()
    db.refresh(po)
    return po_detail(po, user, db)


# ---------------- edit ----------------

@router.put("/{po_id}")
def update_po(po_id: int, body: POIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    po = perm.get_po_for(db, user, po_id)
    perm.ensure_can_edit(user, po)
    data = coerce_po_input(body)
    if data.po_number:
        _reject_duplicate(db, data.po_number, exclude_id=po.id)

    changed = _changed_fields(po, data)
    # Conditional update: only succeeds while the PO is still editable,
    # even if a submit happened between our check and this write.
    res = db.execute(
        update(PurchaseOrder)
        .where(PurchaseOrder.id == po.id, PurchaseOrder.status.in_(perm.EDITABLE_STATUSES))
        .values(po_number=data.po_number, po_date=data.po_date, vendor_name=data.vendor_name,
                document_total=data.document_total)
        .execution_options(synchronize_session=False)
    )
    if res.rowcount != 1:
        db.rollback()
        raise ApiError(409, "locked", "This PO was submitted in the meantime and can no longer be edited.")
    db.execute(delete(LineItem).where(LineItem.po_id == po.id))
    for i, ln in enumerate(data.lines):
        db.add(LineItem(po_id=po.id, position=i, sku=ln.sku, description=ln.description,
                        quantity=ln.quantity, unit_price=ln.unit_price, line_total=ln.line_total))
    if changed:
        db.add(POAction(po_id=po.id, actor_id=user.id, action="EDITED", from_status=po.status,
                        to_status=po.status, remark="Changed: " + ", ".join(changed)))
    _flush_or_duplicate(db, data.po_number)
    db.commit()
    db.expire_all()
    po = db.get(PurchaseOrder, po_id)
    return po_detail(po, user, db)


# ---------------- workflow ----------------

@router.post("/{po_id}/submit")
def submit_po(po_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    po = perm.get_po_for(db, user, po_id)
    perm.ensure_can_submit(user, po)
    # Checks run again here on what is stored, whatever the browser showed.
    result = run_checks(po_to_data(po), db, po.id)
    if not result["ok"]:
        raise ApiError(422, "checks_failed", "This PO has problems that must be fixed before it can be submitted.",
                       result["errors"])
    action = "RESUBMITTED" if po.status == "REJECTED" else "SUBMITTED"
    _transition(db, po, user, from_statuses=perm.EDITABLE_STATUSES, to_status="SUBMITTED",
                action=action, values={"rejection_reason": None})
    return po_detail(db.get(PurchaseOrder, po_id), user, db)


@router.post("/{po_id}/approve")
def approve_po(po_id: int, body: Optional[DecisionIn] = None, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    perm.require_approver(user)
    po = perm.get_po_for(db, user, po_id)
    perm.ensure_can_decide(user, po)
    remark = ((body.remark if body else None) or "").strip() or None
    _transition(db, po, user, from_statuses=("SUBMITTED",), to_status="APPROVED", action="APPROVED", remark=remark)
    return po_detail(db.get(PurchaseOrder, po_id), user, db)


@router.post("/{po_id}/reject")
def reject_po(po_id: int, body: DecisionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    perm.require_approver(user)
    po = perm.get_po_for(db, user, po_id)
    perm.ensure_can_decide(user, po)
    reason = (body.reason or "").strip()
    if not reason:
        raise ApiError(400, "reason_required", "Please give a reason for the rejection.",
                       [{"field": "reason", "code": "required", "message": "A rejection reason is required."}])
    _transition(db, po, user, from_statuses=("SUBMITTED",), to_status="REJECTED", action="REJECTED",
                remark=reason, values={"rejection_reason": reason})
    return po_detail(db.get(PurchaseOrder, po_id), user, db)


# ---------------- helpers ----------------

def _transition(db: Session, po: PurchaseOrder, user: User, from_statuses, to_status: str, action: str,
                remark: Optional[str] = None, values: Optional[Dict] = None) -> None:
    """Atomic status change + history entry in one transaction.

    UPDATE ... WHERE id = ? AND status IN (...) means two simultaneous clicks
    cannot both succeed: the second one updates 0 rows and gets 409.
    """
    from_status = po.status
    res = db.execute(
        update(PurchaseOrder)
        .where(PurchaseOrder.id == po.id, PurchaseOrder.status.in_(from_statuses))
        .values(status=to_status, **(values or {}))
        .execution_options(synchronize_session=False)
    )
    if res.rowcount != 1:
        db.rollback()
        raise ApiError(409, "invalid_status", "This PO was already changed by someone else. Please refresh the page.")
    db.add(POAction(po_id=po.id, actor_id=user.id, action=action, from_status=from_status,
                    to_status=to_status, remark=remark))
    db.commit()
    db.expire_all()
    log.info("po %s id=%s %s->%s by=%s", action.lower(), po.id, from_status, to_status, user.username)


def _apply_data(po: PurchaseOrder, data: POData) -> None:
    po.po_number = data.po_number
    po.po_date = data.po_date
    po.vendor_name = data.vendor_name
    po.document_total = data.document_total
    po.lines = [
        LineItem(position=i, sku=l.sku, description=l.description, quantity=l.quantity,
                 unit_price=l.unit_price, line_total=l.line_total)
        for i, l in enumerate(data.lines)
    ]


def _reject_duplicate(db: Session, po_number: str, exclude_id: Optional[int] = None) -> None:
    from sqlalchemy import select

    q = select(PurchaseOrder.id).where(PurchaseOrder.po_number == po_number)
    if exclude_id is not None:
        q = q.where(PurchaseOrder.id != exclude_id)
    if db.execute(q).first():
        msg = duplicate_message(po_number)
        raise ApiError(409, "duplicate", msg, [{"field": "po_number", "code": "duplicate", "message": msg}])


def _flush_or_duplicate(db: Session, po_number: Optional[str]) -> None:
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        msg = duplicate_message(po_number or "")
        raise ApiError(409, "duplicate", msg, [{"field": "po_number", "code": "duplicate", "message": msg}])


def _changed_fields(po: PurchaseOrder, data: POData) -> List[str]:
    changed = []
    for f in ("po_number", "po_date", "vendor_name", "document_total"):
        if getattr(po, f) != getattr(data, f):
            changed.append(f.replace("_", " "))
    old = [(l.sku, l.description, l.quantity, l.unit_price, l.line_total) for l in po.lines]
    new = [(l.sku, l.description, l.quantity, l.unit_price, l.line_total) for l in data.lines]
    if old != new:
        changed.append("line items")
    return changed
