from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(180), index=True)
    phone: Mapped[str | None] = mapped_column(String(40), index=True)
    address: Mapped[str | None] = mapped_column(String(255))
    gstin: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    payments: Mapped[list["CustomerPayment"]] = relationship(back_populates="customer", cascade="all, delete-orphan")


class CustomerPayment(Base):
    __tablename__ = "customer_payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("bills.id", ondelete="SET NULL"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    payment_method: Mapped[str] = mapped_column(String(20), default="cash", server_default="cash")
    reference: Mapped[str | None] = mapped_column(String(80))
    received_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    customer: Mapped[Customer] = relationship(back_populates="payments")


class Bill(Base):
    __tablename__ = "bills"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    seller_name: Mapped[str | None] = mapped_column(String(180))
    seller_address: Mapped[str | None] = mapped_column(String(255))
    seller_phone: Mapped[str | None] = mapped_column(String(80))
    seller_gstin: Mapped[str | None] = mapped_column(String(20))
    seller_dl_numbers: Mapped[str | None] = mapped_column(String(160))
    pharmacist_name: Mapped[str | None] = mapped_column(String(120))
    pharmacist_qualification: Mapped[str | None] = mapped_column(String(80))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), index=True)
    customer_name_snapshot: Mapped[str | None] = mapped_column(String(180))
    doctor_name: Mapped[str | None] = mapped_column(String(180))
    buyer_gstin: Mapped[str | None] = mapped_column(String(20))
    bill_date: Mapped[date] = mapped_column(Date)
    cases: Mapped[int] = mapped_column(Integer, default=0)
    tax_mode: Mapped[str] = mapped_column(String(20), default="exclusive", server_default="exclusive")
    is_igst: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    total_discount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    sgst_payable: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    cgst_payable: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    igst_payable: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"), server_default="0")
    cr_dr_note: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    round_off: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"), server_default="0")
    grand_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"), server_default="0")
    balance_due: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"), server_default="0")
    payment_method: Mapped[str] = mapped_column(String(20), default="cash", server_default="cash")
    status: Mapped[str] = mapped_column(String(20), default="completed", server_default="completed")
    void_reason: Mapped[str | None] = mapped_column(String(255))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    voided_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    items: Mapped[list["BillItem"]] = relationship(back_populates="bill", cascade="all, delete-orphan")
    returns: Mapped[list["BillReturn"]] = relationship(back_populates="bill", cascade="all, delete-orphan")


class BillItem(Base):
    __tablename__ = "bill_items"
    __table_args__ = (UniqueConstraint("bill_id", "sno", name="uq_bill_line_number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="CASCADE"), index=True)
    sno: Mapped[int] = mapped_column(Integer)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory.id", ondelete="RESTRICT"), index=True)
    product_name: Mapped[str] = mapped_column(String(180))
    o_mrp: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    hsn: Mapped[str] = mapped_column(String(20))
    batch_no: Mapped[str] = mapped_column(String(80))
    exp_date: Mapped[str] = mapped_column(String(10))
    qty: Mapped[int] = mapped_column(Integer)
    free_qty: Mapped[int] = mapped_column(Integer, default=0)
    mrp: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    rate: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    dis_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))
    sgst_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))
    cgst_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))
    igst_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), server_default="0")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    bill: Mapped[Bill] = relationship(back_populates="items")


class BillReturn(Base):
    __tablename__ = "bill_returns"
    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(255))
    refund_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    bill: Mapped[Bill] = relationship(back_populates="returns")
    items: Mapped[list["BillReturnItem"]] = relationship(back_populates="bill_return", cascade="all, delete-orphan")


class BillReturnItem(Base):
    __tablename__ = "bill_return_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    return_id: Mapped[int] = mapped_column(ForeignKey("bill_returns.id", ondelete="CASCADE"), index=True)
    bill_item_id: Mapped[int] = mapped_column(ForeignKey("bill_items.id", ondelete="RESTRICT"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory.id", ondelete="RESTRICT"), index=True)
    qty: Mapped[int] = mapped_column(Integer)
    refund_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    bill_return: Mapped[BillReturn] = relationship(back_populates="items")


class StockNotification(Base):
    __tablename__ = "stock_notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory.id", ondelete="CASCADE"), index=True)
    product_name: Mapped[str] = mapped_column(String(180))
    batch_no: Mapped[str] = mapped_column(String(80))
    remaining_qty: Mapped[int] = mapped_column(Integer)
    threshold_qty: Mapped[int] = mapped_column(Integer)
    message: Mapped[str] = mapped_column(String(255))
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SnsDispatch(Base):
    """Successful SNS sends keyed to avoid repeat alerts after API restarts."""
    __tablename__ = "sns_dispatches"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_key: Mapped[str] = mapped_column(String(140), unique=True)
    event_type: Mapped[str] = mapped_column(String(40))
    sent_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
