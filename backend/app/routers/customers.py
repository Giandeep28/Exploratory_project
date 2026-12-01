from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth import require_auth
from app.billing_models import Bill, BillItem, Customer, CustomerPayment
from app.db import get_db
from app.models import Batch, Medicine, User

router = APIRouter(tags=["customers"])


def q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    phone: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=255)
    gstin: str | None = Field(default=None, max_length=20)
    notes: str | None = None


class CustomerOut(CustomerIn):
    id: int
    balance_due: Decimal = Decimal("0.00")
    total_billed: Decimal = Decimal("0.00")
    bill_count: int = 0
    model_config = ConfigDict(from_attributes=True)


class CustomerPaymentIn(BaseModel):
    amount: Decimal = Field(gt=0)
    bill_id: int | None = None
    payment_method: Literal["cash", "upi", "card"] = "cash"
    reference: str | None = Field(default=None, max_length=80)


@router.get("/customers", response_model=list[CustomerOut])
def list_customers(search: str = Query(default="", max_length=120),
                   with_dues_only: bool = False,
                   offset: int = Query(default=0, ge=0),
                   limit: int = Query(default=200, ge=1, le=1000),
                   db: Session = Depends(get_db)):
    query = select(Customer)
    if search.strip():
        needle = f"%{search.strip()}%"
        query = query.where(or_(Customer.name.ilike(needle), Customer.phone.ilike(needle)))
    customers = db.scalars(query.order_by(Customer.name).offset(offset).limit(limit)).all()
    if not customers:
        return []
    cust_ids = [c.id for c in customers]
    agg_rows = db.execute(
        select(
            Bill.customer_id,
            func.coalesce(func.sum(Bill.grand_total), 0),
            func.coalesce(func.sum(Bill.balance_due), 0),
            func.count(Bill.id),
        )
        .where(Bill.customer_id.in_(cust_ids), Bill.status == "completed")
        .group_by(Bill.customer_id)
    ).all()
    agg_map = {cid: (q2(Decimal(str(tot))), q2(Decimal(str(due))), int(cnt)) for cid, tot, due, cnt in agg_rows}
    out = []
    for c in customers:
        tot, due, cnt = agg_map.get(c.id, (Decimal("0.00"), Decimal("0.00"), 0))
        if with_dues_only and due <= 0:
            continue
        out.append(CustomerOut(
            id=c.id, name=c.name, phone=c.phone, address=c.address,
            gstin=c.gstin, notes=c.notes,
            balance_due=due, total_billed=tot, bill_count=cnt,
        ))
    return out


@router.post("/customers", response_model=CustomerOut, status_code=201)
def create_customer(payload: CustomerIn, db: Session = Depends(get_db)):
    data = payload.model_dump()
    data["name"] = data["name"].strip()
    if not data["name"]:
        raise HTTPException(422, "Customer name cannot be blank")
    for k in ("phone", "address", "gstin", "notes"):
        if isinstance(data[k], str):
            data[k] = data[k].strip() or None
    cust = Customer(**data)
    db.add(cust)
    db.commit()
    db.refresh(cust)
    return CustomerOut(id=cust.id, name=cust.name, phone=cust.phone, address=cust.address, gstin=cust.gstin, notes=cust.notes)


@router.patch("/customers/{customer_id}", response_model=CustomerOut)
def update_customer(customer_id: int, payload: CustomerIn, db: Session = Depends(get_db)):
    cust = db.get(Customer, customer_id)
    if not cust:
        raise HTTPException(404, "Customer not found")
    data = payload.model_dump()
    data["name"] = data["name"].strip()
    if not data["name"]:
        raise HTTPException(422, "Customer name cannot be blank")
    for k, v in data.items():
        if isinstance(v, str):
            v = v.strip() or None
        setattr(cust, k, v)
    db.commit()
    db.refresh(cust)
    return CustomerOut(id=cust.id, name=cust.name, phone=cust.phone, address=cust.address, gstin=cust.gstin, notes=cust.notes)


@router.get("/customers/{customer_id}/ledger")
def customer_ledger(customer_id: int, db: Session = Depends(get_db)):
    cust = db.get(Customer, customer_id)
    if not cust:
        raise HTTPException(404, "Customer not found")
    bills = db.scalars(
        select(Bill).where(Bill.customer_id == customer_id, Bill.status == "completed")
        .order_by(Bill.bill_date.desc(), Bill.id.desc())
    ).all()
    payments = db.scalars(
        select(CustomerPayment).where(CustomerPayment.customer_id == customer_id)
        .order_by(CustomerPayment.created_at.desc(), CustomerPayment.id.desc())
    ).all()
    total_due = q2(sum((b.balance_due for b in bills), Decimal("0.00")))
    return {
        "customer": {"id": cust.id, "name": cust.name, "phone": cust.phone, "address": cust.address, "gstin": cust.gstin},
        "balance_due": str(total_due),
        "bills": [
            {
                "id": b.id, "invoice_no": b.invoice_no, "bill_date": b.bill_date,
                "payment_method": b.payment_method, "grand_total": str(b.grand_total),
                "amount_paid": str(b.amount_paid), "balance_due": str(b.balance_due),
            }
            for b in bills
        ],
        "payments": [
            {
                "id": p.id, "bill_id": p.bill_id, "amount": str(p.amount),
                "payment_method": p.payment_method, "reference": p.reference, "created_at": p.created_at,
            }
            for p in payments
        ],
    }


@router.post("/customers/{customer_id}/payments", status_code=201)
def record_customer_payment(
    customer_id: int,
    payload: CustomerPaymentIn,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db),
):
    cust = db.get(Customer, customer_id)
    if not cust:
        raise HTTPException(404, "Customer not found")
    open_bills_stmt = (
        select(Bill)
        .where(Bill.customer_id == customer_id, Bill.status == "completed", Bill.balance_due > 0)
        .order_by(Bill.bill_date.asc(), Bill.id.asc())
        .with_for_update()
    )
    if payload.bill_id is not None:
        open_bills_stmt = open_bills_stmt.where(Bill.id == payload.bill_id)
    open_bills = db.scalars(open_bills_stmt).all()
    if payload.bill_id is not None and not open_bills:
        raise HTTPException(404, "Open due bill not found for this customer")
    total_open = q2(sum((b.balance_due for b in open_bills), Decimal("0.00")))
    pay_amt = q2(payload.amount)
    if pay_amt > total_open:
        raise HTTPException(409, f"Payment ₹{pay_amt} exceeds total pending balance ₹{total_open}.")

    remaining = pay_amt
    for bill in open_bills:
        if remaining <= 0:
            break
        applied = min(bill.balance_due, remaining)
        bill.amount_paid = q2(bill.amount_paid + applied)
        bill.balance_due = q2(bill.balance_due - applied)
        remaining = q2(remaining - applied)

    payment = CustomerPayment(
        customer_id=customer_id,
        bill_id=payload.bill_id,
        amount=pay_amt,
        payment_method=payload.payment_method,
        reference=(payload.reference or "").strip() or None,
        received_by_user_id=user.id,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return {
        "payment_id": payment.id,
        "amount": str(payment.amount),
        "remaining_balance": str(q2(total_open - pay_amt)),
    }


@router.get("/reports/schedule-register")
def schedule_register(
    date_from: date | None = None,
    date_to: date | None = None,
    schedule_type: str = Query(default=""),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Bill, BillItem, Medicine.schedule_type, Customer.phone)
        .join(BillItem, BillItem.bill_id == Bill.id)
        .join(Batch, Batch.id == BillItem.batch_id)
        .join(Medicine, Medicine.id == Batch.medicine_id)
        .outerjoin(Customer, Customer.id == Bill.customer_id)
        .where(Bill.status == "completed", Medicine.schedule_type.in_(["H", "H1", "X"]))
    )
    if schedule_type in ("H", "H1", "X"):
        stmt = stmt.where(Medicine.schedule_type == schedule_type)
    if date_from:
        stmt = stmt.where(Bill.bill_date >= date_from)
    if date_to:
        stmt = stmt.where(Bill.bill_date <= date_to)
    rows = db.execute(stmt.order_by(Bill.bill_date.desc(), Bill.id.desc())).all()
    return [
        {
            "bill_id": b.id,
            "invoice_no": b.invoice_no,
            "bill_date": b.bill_date.isoformat(),
            "patient_name": b.customer_name_snapshot or "Walk-in",
            "patient_phone": phone or "",
            "doctor_name": b.doctor_name or "",
            "medicine_name": item.product_name,
            "schedule_type": sched,
            "batch_no": item.batch_no,
            "qty": item.qty,
        }
        for b, item, sched, phone in rows
    ]
