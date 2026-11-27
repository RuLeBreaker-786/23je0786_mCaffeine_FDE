"""Every authorization rule in the app lives in this file.

The UI only *hides* buttons using `allowed_actions`; the routes call the
`ensure_*` functions below before doing anything, so the rules hold for
curl/Postman too.

Status codes:
  401  no valid login                        (security.current_user)
  403  logged in, but your role/ownership forbids the action
  404  the PO does not exist *or you are not allowed to see it*.
       We deliberately do not say 403 here: a 403 would confirm that PO id 17
       exists and belongs to someone else, which lets a user enumerate other
       teams' POs. 404 reveals nothing.
  409  the action is not valid for the PO's current status
       (e.g. approving twice, editing a SUBMITTED PO).
"""
from typing import Dict, Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import PurchaseOrder, User

EDITABLE_STATUSES = ("DRAFT", "REJECTED")


# ---------- who can see what ----------

def can_view(user: User, po: PurchaseOrder) -> bool:
    if po.creator_id == user.id:
        return True  # creators always see their own POs, any status
    if user.is_approver and po.status != "DRAFT":
        return True  # approvers see every creator's POs once submitted (drafts stay private)
    return False


def visible_pos_query(user: User, scope: str = "all"):
    """SQL filter matching `can_view` exactly, plus the list tabs."""
    q = select(PurchaseOrder)
    if scope == "mine":
        return q.where(PurchaseOrder.creator_id == user.id)
    if scope == "queue":
        require_approver(user)
        # Things *this* user may decide: submitted, and not their own.
        return q.where(PurchaseOrder.status == "SUBMITTED", PurchaseOrder.creator_id != user.id)
    if scope == "decided":
        require_approver(user)
        return q.where(PurchaseOrder.status.in_(("APPROVED", "REJECTED")))
    conds = [PurchaseOrder.creator_id == user.id]
    if user.is_approver:
        conds.append(PurchaseOrder.status != "DRAFT")
    return q.where(or_(*conds))


def get_po_for(db: Session, user: User, po_id: int) -> PurchaseOrder:
    po: Optional[PurchaseOrder] = db.get(PurchaseOrder, po_id)
    if po is None or not can_view(user, po):
        raise ApiError(404, "not_found", "Purchase order not found.")
    return po


# ---------- role checks ----------

def require_creator(user: User) -> None:
    if not user.is_creator:
        raise ApiError(403, "forbidden", "Only Creators can raise or edit purchase orders.")


def require_approver(user: User) -> None:
    if not user.is_approver:
        raise ApiError(403, "forbidden", "Only Approvers can approve or reject purchase orders.")


# ---------- per-action rules ----------

def ensure_can_edit(user: User, po: PurchaseOrder) -> None:
    require_creator(user)
    if po.creator_id != user.id:
        # Approvers can *see* submitted POs but never change their contents.
        raise ApiError(403, "forbidden", "Only the person who created this PO can change it.")
    if po.status not in EDITABLE_STATUSES:
        raise ApiError(409, "locked", f"This PO is {po.status} and can no longer be edited.")


def ensure_can_submit(user: User, po: PurchaseOrder) -> None:
    require_creator(user)
    if po.creator_id != user.id:
        raise ApiError(403, "forbidden", "Only the person who created this PO can submit it.")
    if po.status not in EDITABLE_STATUSES:
        raise ApiError(409, "invalid_status", f"This PO is already {po.status}.")


def ensure_can_decide(user: User, po: PurchaseOrder) -> None:
    require_approver(user)
    if po.creator_id == user.id:
        # Separation of duties: holds even for lead1, who has both roles.
        raise ApiError(403, "own_po", "You cannot approve or reject a PO you created.")
    if po.status != "SUBMITTED":
        raise ApiError(409, "invalid_status", f"Only SUBMITTED POs can be decided; this one is {po.status}.")


def allowed_actions(user: User, po: PurchaseOrder) -> Dict[str, bool]:
    """For the UI only. Never used as the actual check."""

    def ok(fn) -> bool:
        try:
            fn(user, po)
            return True
        except ApiError:
            return False

    return {
        "edit": ok(ensure_can_edit),
        "submit": ok(ensure_can_submit),
        "decide": ok(ensure_can_decide),
    }
