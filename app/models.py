"""Tables.

Money is stored as NUMERIC(14,2) and handled as Python Decimal end to end
(never float). Dates are stored as DATE (ISO) and shown as DD-MM-YYYY.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

STATUSES = ("DRAFT", "SUBMITTED", "APPROVED", "REJECTED")
EXTRACTION_METHODS = ("text_layer", "ocr", "manual")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    is_creator: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_approver: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def roles(self) -> List[str]:
        r = []
        if self.is_creator:
            r.append("creator")
        if self.is_approver:
            r.append("approver")
        return r


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint(f"status IN {STATUSES}", name="ck_po_status"),
        CheckConstraint(f"extraction_method IN {EXTRACTION_METHODS}", name="ck_po_extraction"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The duplicate guard lives in the database: UNIQUE on the normalised PO number.
    # NULL is allowed so an unreadable scan can be saved as a draft before the
    # creator types the number in (NULLs never collide with each other).
    po_number: Mapped[Optional[str]] = mapped_column(String(64), unique=True, nullable=True)
    po_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    vendor_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    document_total: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT", index=True)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)

    extraction_method: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    extraction_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    pdf_key: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    pdf_filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    pdf_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    creator: Mapped[User] = relationship(lazy="joined")
    lines: Mapped[List["LineItem"]] = relationship(
        back_populates="po", cascade="all, delete-orphan", order_by="LineItem.position"
    )
    actions: Mapped[List["POAction"]] = relationship(
        back_populates="po", order_by="POAction.id", viewonly=True
    )


class LineItem(Base):
    __tablename__ = "po_line_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    sku: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    quantity: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 3), nullable=True)
    unit_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    line_total: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)

    po: Mapped[PurchaseOrder] = relationship(back_populates="lines")


class POAction(Base):
    """Append-only action history. The API exposes no update/delete for it,
    and on Postgres a trigger refuses UPDATE/DELETE (see db.py)."""

    __tablename__ = "po_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id"), index=True, nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    from_status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    to_status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Server time from the database clock, never from the browser.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    actor: Mapped[User] = relationship(lazy="joined")
    po: Mapped[PurchaseOrder] = relationship(back_populates="actions")
