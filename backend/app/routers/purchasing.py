from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth import require_auth, require_manager_or_admin
from app.db import get_db
from app.models import (
    Batch,
    Medicine,
    PurchaseInvoice,
    PurchaseOrder,
    PurchaseOrderItem,
    SourceDocument,
    StockMovement,
    Supplier,
    SupplierPayment,
    User,
)
from app.services.inventory import stock_rows
from app.time_utils import store_today

router = APIRouter(tags=["purchasing"])


def q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class PoItemIn(BaseModel):
    medicine_id: int
    ordered_qty: int = Field(gt=0)
    expected_purchase_rate: float | None = Field(default=None, ge=0)


class PoCreate(BaseModel):
    supplier_id: int
    po_number: str | None = Field(default=None, max_length=40)
    order_date: date | None = None
    expected_date: date | None = None
    notes: str | None = None
    items: list[PoItemIn] = Field(min_length=1)


class PoReceiveLine(BaseModel):
    medicine_id: int
    batch_no: str = Field(min_length=1, max_length=80)
    manufacturing_date: date | None = None
    expiry_date: date
    quantity: int = Field(gt=0)
    hsn: str | None = Field(default=None, max_length=20)
    mrp: float | None = Field(default=None, ge=0)
    purchase_rate: float | None = Field(default=None, ge=0)
    rate: float | None = Field(default=None, ge=0)
    sgst_percent: float = Field(default=0, ge=0, le=100)
    cgst_percent: float = Field(default=0, ge=0, le=100)
    shelf_section: str | None = Field(default=None, max_length=100)


class PoReceiveIn(BaseModel):
    invoice_number: str | None = Field(default=None, max_length=80)
    invoice_date: date | None = None
    total_amount: Decimal | None = Field(default=None, ge=0)
    items: list[PoReceiveLine] = Field(min_length=1)


class SupplierPaymentIn(BaseModel):
    amount: Decimal = Field(gt=0)
    purchase_invoice_id: int | None = None
    payment_method: Literal["cash", "upi", "bank", "cheque"] = "bank"
    reference: str | None = Field(default=None, max_length=80)


class PurchaseReturnIn(BaseModel):
    batch_id: int
    quantity: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=255)


@router.get("/purchase-orders/suggested-low-stock")
def suggested_low_stock(db: Session = Depends(get_db)):
    rows = stock_rows(db, status_filter="low_stock", limit=500)
    return [
        {
            "medicine_id": r["id"],
            "name": r["name"],
            "current_qty": r["quantity"],
            "threshold_qty": r["threshold_qty"],
            "suggested_qty": max(10, (r["threshold_qty"] * 2) - r["quantity"]),
        }
        for r in rows
    ]


@router.get("/purchase-orders")
def list_purchase_orders(limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)):
    orders = db.scalars(
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.items))
        .order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc())
        .limit(limit)
    ).all()
    sup_names = dict(db.execute(select(Supplier.id, Supplier.name)).all())
    med_names = dict(db.execute(select(Medicine.id, Medicine.name)).all())
    return [
        {
            "id": o.id,
            "po_number": o.po_number,
            "supplier_id": o.supplier_id,
            "supplier_name": sup_names.get(o.supplier_id, "Supplier"),
            "order_date": o.order_date.isoformat(),
            "expected_date": o.expected_date.isoformat() if o.expected_date else None,
            "status": o.status,
            "notes": o.notes,
            "items": [
                {
                    "id": i.id,
                    "medicine_id": i.medicine_id,
                    "medicine_name": med_names.get(i.medicine_id, "Medicine"),
                    "ordered_qty": i.ordered_qty,
                    "received_qty": i.received_qty,
                    "expected_purchase_rate": float(i.expected_purchase_rate) if i.expected_purchase_rate is not None else None,
                }
                for i in o.items
            ],
        }
        for o in orders
    ]


@router.post("/purchase-orders", status_code=201)
def create_purchase_order(payload: PoCreate, user: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    supplier = db.get(Supplier, payload.supplier_id)
    if not supplier:
        raise HTTPException(404, "Supplier not found")
    today = store_today()
    po_no = (payload.po_number or "").strip()
    if not po_no:
        count = (db.scalar(select(func.count(PurchaseOrder.id))) or 0) + 1
        po_no = f"PO-{today.year}-{count:04d}"
        while db.scalar(select(PurchaseOrder.id).where(PurchaseOrder.po_number == po_no)):
            count += 1
            po_no = f"PO-{today.year}-{count:04d}"
    po = PurchaseOrder(
        po_number=po_no,
        supplier_id=payload.supplier_id,
        order_date=payload.order_date or today,
        expected_date=payload.expected_date,
        status="ordered",
        notes=(payload.notes or "").strip() or None,
        created_by_user_id=user.id,
    )
    for item in payload.items:
        if not db.get(Medicine, item.medicine_id):
            raise HTTPException(404, f"Medicine ID {item.medicine_id} not found")
        po.items.append(PurchaseOrderItem(
            medicine_id=item.medicine_id,
            ordered_qty=item.ordered_qty,
            expected_purchase_rate=item.expected_purchase_rate,
        ))
    db.add(po)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "PO number already exists") from exc
    db.refresh(po)
    return {"id": po.id, "po_number": po.po_number, "status": po.status}


@router.post("/purchase-orders/{po_id}/receive")
def receive_purchase_order(po_id: int, payload: PoReceiveIn, user: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    po = db.scalar(select(PurchaseOrder).options(selectinload(PurchaseOrder.items)).where(PurchaseOrder.id == po_id).with_for_update())
    if not po:
        raise HTTPException(404, "Purchase order not found")
    if po.status in ("received", "cancelled"):
        raise HTTPException(409, f"Cannot receive a {po.status} purchase order")
    supplier = db.get(Supplier, po.supplier_id)
    today = store_today()
    computed_total = Decimal("0.00")

    try:
        for line in payload.items:
            if line.manufacturing_date and line.manufacturing_date > line.expiry_date:
                raise HTTPException(422, "Manufacturing date must precede expiry date")
            med = db.get(Medicine, line.medicine_id)
            if not med:
                raise HTTPException(404, f"Medicine ID {line.medicine_id} not found")
            batch_no = line.batch_no.strip()
            existing_batch = db.scalar(
                select(Batch).where(Batch.medicine_id == line.medicine_id, Batch.batch_no == batch_no).with_for_update()
            )
            if existing_batch:
                existing_batch.quantity += line.quantity
                if line.purchase_rate is not None:
                    existing_batch.purchase_rate = line.purchase_rate
                if line.rate is not None:
                    existing_batch.rate = line.rate
                if line.mrp is not None:
                    existing_batch.mrp = line.mrp
                batch = existing_batch
            else:
                batch = Batch(
                    medicine_id=line.medicine_id,
                    supplier_id=po.supplier_id,
                    batch_no=batch_no,
                    manufacturing_date=line.manufacturing_date,
                    expiry_date=line.expiry_date,
                    quantity=line.quantity,
                    hsn=line.hsn,
                    mrp=line.mrp,
                    purchase_rate=line.purchase_rate,
                    rate=line.rate,
                    sgst_percent=line.sgst_percent,
                    cgst_percent=line.cgst_percent,
                    shelf_section=line.shelf_section,
                )
                db.add(batch)
                db.flush()

            db.add(StockMovement(
                batch_id=batch.id,
                movement_type="received",
                quantity_delta=line.quantity,
                reason=f"PO {po.po_number} received",
                reference=po.po_number,
                user_id=user.id,
            ))
            for po_item in po.items:
                if po_item.medicine_id == line.medicine_id:
                    po_item.received_qty += line.quantity
            line_cost = Decimal(str(line.purchase_rate if line.purchase_rate is not None else (med.price or 0))) * line.quantity
            computed_total += q2(line_cost)

        po.status = "received"
        inv_num = (payload.invoice_number or "").strip()
        if inv_num:
            inv_date = payload.invoice_date or today
            due_date = inv_date + timedelta(days=supplier.payment_terms_days) if supplier and supplier.payment_terms_days > 0 else None
            tot = q2(payload.total_amount if payload.total_amount is not None else computed_total)
            db.add(PurchaseInvoice(
                supplier_id=po.supplier_id,
                po_id=po.id,
                invoice_number=inv_num,
                invoice_date=inv_date,
                due_date=due_date,
                total_amount=float(tot),
                paid_amount=0.0,
                balance_due=float(tot),
            ))
            if not db.scalar(select(SourceDocument.id).where(SourceDocument.document_number == inv_num)):
                db.add(SourceDocument(
                    document_type="supplier_invoice",
                    supplier_name=supplier.name if supplier else "Supplier",
                    document_number=inv_num,
                    document_date=inv_date,
                ))
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    return {"id": po.id, "po_number": po.po_number, "status": po.status}


@router.get("/purchase-invoices")
def list_purchase_invoices(supplier_id: int | None = None, db: Session = Depends(get_db)):
    stmt = select(PurchaseInvoice)
    if supplier_id is not None:
        stmt = stmt.where(PurchaseInvoice.supplier_id == supplier_id)
    rows = db.scalars(stmt.order_by(PurchaseInvoice.invoice_date.desc(), PurchaseInvoice.id.desc()).limit(200)).all()
    sup_names = dict(db.execute(select(Supplier.id, Supplier.name)).all())
    return [
        {
            "id": r.id,
            "supplier_id": r.supplier_id,
            "supplier_name": sup_names.get(r.supplier_id, "Supplier"),
            "invoice_number": r.invoice_number,
            "invoice_date": r.invoice_date.isoformat(),
            "due_date": r.due_date.isoformat() if r.due_date else None,
            "total_amount": float(r.total_amount),
            "paid_amount": float(r.paid_amount),
            "balance_due": float(r.balance_due),
        }
        for r in rows
    ]


@router.post("/suppliers/{supplier_id}/payments", status_code=201)
def record_supplier_payment(supplier_id: int, payload: SupplierPaymentIn, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    if not db.get(Supplier, supplier_id):
        raise HTTPException(404, "Supplier not found")
    stmt = (
        select(PurchaseInvoice)
        .where(PurchaseInvoice.supplier_id == supplier_id, PurchaseInvoice.balance_due > 0)
        .order_by(PurchaseInvoice.invoice_date.asc(), PurchaseInvoice.id.asc())
        .with_for_update()
    )
    if payload.purchase_invoice_id is not None:
        stmt = stmt.where(PurchaseInvoice.id == payload.purchase_invoice_id)
    invoices = db.scalars(stmt).all()
    total_due = q2(sum((Decimal(str(inv.balance_due)) for inv in invoices), Decimal("0.00")))
    pay_amt = q2(payload.amount)
    if pay_amt > total_due:
        raise HTTPException(409, f"Payment ₹{pay_amt} exceeds pending supplier balance ₹{total_due}.")
    remaining = pay_amt
    for inv in invoices:
        if remaining <= 0:
            break
        inv_due = Decimal(str(inv.balance_due))
        applied = min(inv_due, remaining)
        inv.paid_amount = float(q2(Decimal(str(inv.paid_amount)) + applied))
        inv.balance_due = float(q2(inv_due - applied))
        remaining = q2(remaining - applied)
    db.add(SupplierPayment(
        supplier_id=supplier_id,
        purchase_invoice_id=payload.purchase_invoice_id,
        amount=float(pay_amt),
        payment_method=payload.payment_method,
        reference=(payload.reference or "").strip() or None,
        paid_by_user_id=user.id,
    ))
    db.commit()
    return {"paid": str(pay_amt), "remaining_balance": str(q2(total_due - pay_amt))}


@router.post("/purchase-returns", status_code=201)
def return_stock_to_supplier(payload: PurchaseReturnIn, user: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, "Enter a reason of at least 3 characters")
    batch = db.scalar(select(Batch).where(Batch.id == payload.batch_id).with_for_update())
    if not batch:
        raise HTTPException(404, "Batch not found")
    if batch.quantity < payload.quantity:
        raise HTTPException(409, f"Insufficient units in batch {batch.batch_no} (available {batch.quantity})")
    batch.quantity -= payload.quantity
    db.add(StockMovement(
        batch_id=batch.id,
        movement_type="purchase_return",
        quantity_delta=-payload.quantity,
        reason=f"Returned to supplier: {reason}",
        reference=batch.batch_no,
        user_id=user.id,
    ))
    db.commit()
    return {"batch_id": batch.id, "remaining_quantity": batch.quantity}
