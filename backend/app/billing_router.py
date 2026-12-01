import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth import require_admin, require_auth
from app.billing_models import Bill, BillItem, BillReturn, BillReturnItem, Customer, StockNotification
from app.billing_schemas import (
    AllocateRequest,
    AllocatedBatchOut,
    BillCreate,
    BillHistoryOut,
    BillItemOut,
    BillResponse,
    BillReturnCreate,
    BillReturnOut,
    GstSlabSummary,
    InventoryOptionOut,
    StockAlertOut,
)
from app.db import get_db
from app.models import Batch, Medicine, StockMovement, StoreSettings, User
from app.services.notifications import send_low_stock_alert
from app.time_utils import store_today

router = APIRouter(prefix="/billing", tags=["Billing"])


def q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def as_decimal(value, fallback="0.00") -> Decimal:
    return Decimal(str(value if value is not None else fallback))


def expiry_label(value: date) -> str:
    return value.strftime("%m/%y")


def _compute_line_amounts(
    qty: int,
    rate: Decimal,
    dis_percent: Decimal,
    sgst_percent: Decimal,
    cgst_percent: Decimal,
    igst_percent: Decimal,
    tax_mode: str,
    is_igst: bool,
) -> dict[str, Decimal]:
    """Calculate discount, taxable base, and GST split for exclusive or inclusive MRP pricing."""
    gross = Decimal(qty) * rate
    discount = q2(gross * dis_percent / Decimal("100"))
    net_after_disc = q2(gross - discount)

    eff_sgst_pct = Decimal("0.00") if is_igst else sgst_percent
    eff_cgst_pct = Decimal("0.00") if is_igst else cgst_percent
    eff_igst_pct = (igst_percent if igst_percent > 0 else sgst_percent + cgst_percent) if is_igst else Decimal("0.00")
    total_pct = eff_igst_pct if is_igst else (eff_sgst_pct + eff_cgst_pct)

    if tax_mode == "inclusive" and total_pct > 0:
        taxable = q2(net_after_disc * Decimal("100") / (Decimal("100") + total_pct))
        tax_total = q2(net_after_disc - taxable)
        if is_igst:
            sgst = Decimal("0.00")
            cgst = Decimal("0.00")
            igst = tax_total
        else:
            sgst = q2(tax_total * eff_sgst_pct / total_pct)
            cgst = q2(tax_total - sgst)
            igst = Decimal("0.00")
    else:
        taxable = net_after_disc
        sgst = q2(taxable * eff_sgst_pct / Decimal("100"))
        cgst = q2(taxable * eff_cgst_pct / Decimal("100"))
        igst = q2(taxable * eff_igst_pct / Decimal("100"))

    return {
        "discount": discount,
        "taxable": taxable,
        "sgst": sgst,
        "cgst": cgst,
        "igst": igst,
        "sgst_percent": eff_sgst_pct,
        "cgst_percent": eff_cgst_pct,
        "igst_percent": eff_igst_pct,
        "total_pct": total_pct,
        "gross_with_tax": q2(taxable + sgst + cgst + igst),
    }


def build_gst_slabs(items: list[BillItem], tax_mode: str = "exclusive", is_igst: bool = False) -> list[GstSlabSummary]:
    slabs: Dict[str, Dict[str, Decimal]] = {
        f"GST {rate:.2f}": {"taxable": Decimal("0"), "disc": Decimal("0"), "sgst": Decimal("0"), "cgst": Decimal("0"), "igst": Decimal("0")}
        for rate in (5, 12, 18, 28)
    }
    slabs["EXPT. GST"] = {"taxable": Decimal("0"), "disc": Decimal("0"), "sgst": Decimal("0"), "cgst": Decimal("0"), "igst": Decimal("0")}
    for item in items:
        calc = _compute_line_amounts(
            item.qty, item.rate, item.dis_percent,
            item.sgst_percent, item.cgst_percent, item.igst_percent,
            tax_mode=tax_mode, is_igst=is_igst,
        )
        total_rate = calc["total_pct"]
        key = f"GST {total_rate:.2f}" if total_rate in (Decimal("5"), Decimal("12"), Decimal("18"), Decimal("28")) else "EXPT. GST"
        slabs[key]["taxable"] += calc["taxable"]
        slabs[key]["disc"] += calc["discount"]
        slabs[key]["sgst"] += calc["sgst"]
        slabs[key]["cgst"] += calc["cgst"]
        slabs[key]["igst"] += calc["igst"]
    return [GstSlabSummary(
        slab_label=label, taxable_total=q2(values["taxable"]), discount=q2(values["disc"]),
        sgst=q2(values["sgst"]), cgst=q2(values["cgst"]), igst=q2(values["igst"]),
        total_gst=q2(values["sgst"] + values["cgst"] + values["igst"]),
    ) for label, values in slabs.items()]


def _returned_qty_map(returns: list[BillReturn]) -> dict[int, int]:
    counts: dict[int, int] = {}
    for ret in returns:
        for ret_item in ret.items:
            counts[ret_item.bill_item_id] = counts.get(ret_item.bill_item_id, 0) + ret_item.qty
    return counts


def bill_response(bill: Bill, alerts: list[StockNotification] | None = None) -> BillResponse:
    items = list(bill.items)
    returns = list(bill.returns)
    returned_map = _returned_qty_map(returns)
    item_outs = []
    for item in items:
        out = BillItemOut.model_validate(item)
        out.returned_qty = returned_map.get(item.id, 0)
        item_outs.append(out)

    return BillResponse(
        id=bill.id, invoice_no=bill.invoice_no, seller_name=bill.seller_name,
        seller_address=bill.seller_address, seller_phone=bill.seller_phone,
        seller_gstin=bill.seller_gstin, seller_dl_numbers=bill.seller_dl_numbers,
        pharmacist_name=bill.pharmacist_name,
        pharmacist_qualification=bill.pharmacist_qualification,
        customer_id=bill.customer_id,
        customer_name_snapshot=bill.customer_name_snapshot,
        doctor_name=bill.doctor_name,
        buyer_gstin=bill.buyer_gstin,
        bill_date=bill.bill_date, cases=bill.cases,
        tax_mode=bill.tax_mode, is_igst=bill.is_igst,
        subtotal=bill.subtotal, total_discount=bill.total_discount, sgst_payable=bill.sgst_payable,
        cgst_payable=bill.cgst_payable, igst_payable=bill.igst_payable,
        cr_dr_note=bill.cr_dr_note, round_off=bill.round_off, grand_total=bill.grand_total,
        amount_paid=bill.amount_paid, balance_due=bill.balance_due,
        payment_method=bill.payment_method,
        status=bill.status, void_reason=bill.void_reason, voided_at=bill.voided_at,
        items=item_outs,
        returns=[BillReturnOut.model_validate(r) for r in returns],
        gst_summary=build_gst_slabs(items, tax_mode=bill.tax_mode, is_igst=bill.is_igst),
        low_stock_alerts=[StockAlertOut.model_validate(alert) for alert in (alerts or [])],
    )


def _load_full_bill(db: Session, bill_id: int, lock: bool = False) -> Bill | None:
    stmt = (
        select(Bill)
        .options(
            selectinload(Bill.items),
            selectinload(Bill.returns).selectinload(BillReturn.items),
        )
        .where(Bill.id == bill_id)
    )
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


@router.get("/next-invoice-no")
def next_invoice_number(db: Session = Depends(get_db)):
    latest = db.scalar(select(Bill.invoice_no).where(Bill.status != "draft").order_by(Bill.id.desc()).limit(1))
    year = store_today().year
    if latest:
        match = re.search(r"^(.*?)(\d+)$", latest.strip())
        if match:
            prefix, digits = match.group(1), match.group(2)
            candidate = f"{prefix}{int(digits) + 1:0{len(digits)}d}"
            while db.scalar(select(Bill.id).where(func.lower(func.trim(Bill.invoice_no)) == candidate.casefold())):
                digits = str(int(digits) + 1).zfill(len(digits))
                candidate = f"{prefix}{int(digits) + 1:0{len(digits)}d}"
            return {"invoice_no": candidate}
    store = db.scalar(select(StoreSettings).order_by(StoreSettings.id).limit(1))
    inv_prefix = (store.invoice_prefix.strip() if store and store.invoice_prefix else "SSM") or "SSM"
    total = db.scalar(select(func.count(Bill.id)).where(Bill.status != "draft")) or 0
    seq = total + 1
    candidate = f"{inv_prefix}-{year}-{seq:04d}"
    while db.scalar(select(Bill.id).where(func.lower(func.trim(Bill.invoice_no)) == candidate.casefold())):
        seq += 1
        candidate = f"{inv_prefix}-{year}-{seq:04d}"
    return {"invoice_no": candidate}


@router.get("/bills", response_model=list[BillHistoryOut])
def list_bills(search: str = Query(default="", max_length=120),
               status_filter: str | None = Query(default=None, alias="status"),
               date_from: date | None = None, date_to: date | None = None,
               offset: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=100),
               db: Session = Depends(get_db)):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="Start date must be on or before end date.")
    query = select(Bill)
    if status_filter:
        query = query.where(Bill.status == status_filter)
    else:
        query = query.where(Bill.status != "draft")
    if search.strip():
        needle = f"%{search.strip()}%"
        query = query.where(or_(Bill.invoice_no.ilike(needle), Bill.items.any(BillItem.product_name.ilike(needle))))
    if date_from:
        query = query.where(Bill.bill_date >= date_from)
    if date_to:
        query = query.where(Bill.bill_date <= date_to)
    return db.scalars(query.order_by(Bill.created_at.desc(), Bill.id.desc()).offset(offset).limit(limit)).all()


@router.get("/bills/{bill_id}", response_model=BillResponse)
def get_bill(bill_id: int, db: Session = Depends(get_db)):
    bill = _load_full_bill(db, bill_id)
    if bill is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return bill_response(bill)


@router.post("/bills/{bill_id}/void", response_model=BillResponse)
def void_bill(bill_id: int, reason: str = Query(min_length=3, max_length=255),
              user: User = Depends(require_admin), db: Session = Depends(get_db)):
    bill = _load_full_bill(db, bill_id, lock=True)
    if bill is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if bill.status == "draft":
        raise HTTPException(status_code=409, detail="Held draft bills have not deducted stock; discard the draft instead.")
    if bill.status == "voided":
        raise HTTPException(status_code=409, detail="This invoice has already been cancelled.")
    if bill.returns:
        raise HTTPException(status_code=409, detail="This invoice has partial returns. Return any remaining items instead of voiding the full bill.")
    try:
        for item in bill.items:
            batch = db.scalar(select(Batch).where(Batch.id == item.batch_id).with_for_update())
            if batch is None:
                raise HTTPException(status_code=409, detail=f"Batch {item.batch_no} is missing; stock could not be restored.")
            restored = item.qty + item.free_qty
            batch.quantity += restored
            db.add(StockMovement(batch_id=batch.id, movement_type="bill_void", quantity_delta=restored,
                                 reason=reason.strip(), reference=bill.invoice_no, user_id=user.id))
        bill.status = "voided"
        bill.void_reason = reason.strip()
        bill.voided_at = func.now()
        bill.voided_by_user_id = user.id
        bill.balance_due = Decimal("0.00")
        db.commit()
        db.expire_all()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not cancel invoice; stock was not changed.") from exc
    return bill_response(_load_full_bill(db, bill_id))


@router.post("/bills/{bill_id}/returns", response_model=BillResponse, status_code=status.HTTP_201_CREATED)
def return_bill_items(bill_id: int, payload: BillReturnCreate,
                      user: User = Depends(require_auth), db: Session = Depends(get_db)):
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="Enter a reason of at least 3 characters.")
    bill = _load_full_bill(db, bill_id, lock=True)
    if bill is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if bill.status != "completed":
        raise HTTPException(status_code=409, detail="Only completed invoices support item returns.")

    items_by_id = {item.id: item for item in bill.items}
    prior_returned = _returned_qty_map(bill.returns)
    requested_by_item: dict[int, int] = {}
    for line in payload.items:
        requested_by_item[line.bill_item_id] = requested_by_item.get(line.bill_item_id, 0) + line.qty

    bill_return = BillReturn(bill_id=bill.id, reason=reason, refund_amount=Decimal("0.00"), user_id=user.id)
    db.add(bill_return)
    total_refund = Decimal("0.00")

    try:
        db.flush()
        for item_id, ret_qty in requested_by_item.items():
            bill_item = items_by_id.get(item_id)
            if bill_item is None:
                raise HTTPException(status_code=404, detail=f"Bill item {item_id} does not belong to this invoice.")
            already = prior_returned.get(item_id, 0)
            remaining = bill_item.qty - already
            if ret_qty > remaining:
                raise HTTPException(
                    status_code=409,
                    detail=f"Cannot return {ret_qty} of {bill_item.product_name}; only {remaining} unit(s) remain returnable.",
                )
            batch = db.scalar(select(Batch).where(Batch.id == bill_item.batch_id).with_for_update())
            if batch is None:
                raise HTTPException(status_code=409, detail=f"Batch {bill_item.batch_no} is missing; stock could not be restored.")

            calc = _compute_line_amounts(
                bill_item.qty, bill_item.rate, bill_item.dis_percent,
                bill_item.sgst_percent, bill_item.cgst_percent, bill_item.igst_percent,
                tax_mode=bill.tax_mode, is_igst=bill.is_igst,
            )
            line_gross_with_gst = calc["gross_with_tax"]
            refund = q2(line_gross_with_gst * Decimal(ret_qty) / Decimal(bill_item.qty))
            total_refund += refund

            batch.quantity += ret_qty
            db.add(StockMovement(
                batch_id=batch.id,
                movement_type="bill_return",
                quantity_delta=ret_qty,
                reason=reason,
                reference=bill.invoice_no,
                user_id=user.id,
            ))
            bill_return.items.append(BillReturnItem(
                return_id=bill_return.id,
                bill_item_id=bill_item.id,
                batch_id=batch.id,
                qty=ret_qty,
                refund_amount=refund,
            ))
        bill_return.refund_amount = q2(total_refund)
        if bill.balance_due > 0:
            bill.balance_due = max(Decimal("0.00"), q2(bill.balance_due - bill_return.refund_amount))
        db.commit()
        db.expire_all()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not record return; stock was not changed.") from exc

    return bill_response(_load_full_bill(db, bill_id))


@router.get("/inventory", response_model=list[InventoryOptionOut])
def list_available_inventory(search: str = "",
                             offset: int = Query(default=0, ge=0),
                             limit: int = Query(default=1000, ge=1, le=2000),
                             db: Session = Depends(get_db)):
    query = (select(Batch, Medicine).join(Medicine, Medicine.id == Batch.medicine_id)
             .where(Batch.quantity > 0, Batch.expiry_date >= store_today()))
    if search.strip():
        needle = f"%{search.strip()}%"
        query = query.where(or_(
            Medicine.name.ilike(needle),
            Medicine.brand_name.ilike(needle),
            Batch.batch_no.ilike(needle),
            Medicine.barcode == search.strip(),
        ))
    rows = db.execute(query.order_by(Medicine.name, Batch.expiry_date).offset(offset).limit(limit)).all()
    return [{
        "id": batch.id,
        "medicine_id": medicine.id,
        "product_name": medicine.name,
        "brand_name": medicine.brand_name or "",
        "schedule_type": medicine.schedule_type or "OTC",
        "barcode": medicine.barcode,
        "hsn": batch.hsn or "",
        "batch_no": batch.batch_no,
        "exp_date": expiry_label(batch.expiry_date),
        "o_mrp": as_decimal(batch.o_mrp),
        "mrp": as_decimal(batch.mrp, medicine.price),
        "rate": as_decimal(batch.rate, medicine.price),
        "sgst_percent": as_decimal(batch.sgst_percent),
        "cgst_percent": as_decimal(batch.cgst_percent),
        "quantity": batch.quantity,
        "low_stock_threshold": medicine.threshold_qty,
    } for batch, medicine in rows]


@router.post("/allocate", response_model=list[AllocatedBatchOut])
def allocate_fefo_batches(payload: AllocateRequest, db: Session = Depends(get_db)):
    """Suggest FEFO batch allocations for a requested quantity without mutating stock."""
    medicine = db.get(Medicine, payload.medicine_id)
    if medicine is None:
        raise HTTPException(404, "Medicine not found.")
    batches = db.scalars(
        select(Batch)
        .where(Batch.medicine_id == payload.medicine_id, Batch.quantity > 0, Batch.expiry_date >= store_today())
        .order_by(Batch.expiry_date, Batch.id)
    ).all()
    total_available = sum(b.quantity for b in batches)
    if total_available < payload.qty:
        raise HTTPException(
            status_code=409,
            detail=f"Insufficient unexpired stock for {medicine.name}. Available: {total_available}, requested: {payload.qty}.",
        )
    remaining = payload.qty
    allocated: list[AllocatedBatchOut] = []
    for batch in batches:
        taken = min(batch.quantity, remaining)
        allocated.append(AllocatedBatchOut(
            batch_id=batch.id,
            medicine_id=medicine.id,
            product_name=medicine.name,
            hsn=batch.hsn or "",
            batch_no=batch.batch_no,
            exp_date=expiry_label(batch.expiry_date),
            o_mrp=as_decimal(batch.o_mrp),
            mrp=as_decimal(batch.mrp, medicine.price),
            rate=as_decimal(batch.rate, medicine.price),
            sgst_percent=as_decimal(batch.sgst_percent),
            cgst_percent=as_decimal(batch.cgst_percent),
            available_qty=batch.quantity,
            allocated_qty=taken,
        ))
        remaining -= taken
        if remaining == 0:
            break
    return allocated


@router.post("/bills/draft", response_model=BillResponse, status_code=status.HTTP_201_CREATED)
def hold_draft_bill(payload: BillCreate, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    """Save a held/draft bill without deducting stock."""
    today = store_today()
    bill_date = payload.bill_date or today
    invoice_no = payload.invoice_no.strip()
    if not invoice_no:
        raise HTTPException(status_code=422, detail="Enter an invoice number.")
    existing = db.scalar(select(Bill.id).where(func.lower(func.trim(Bill.invoice_no)) == invoice_no.casefold()))
    if existing:
        raise HTTPException(status_code=409, detail="That invoice or draft number already exists.")

    bill = Bill(
        invoice_no=invoice_no,
        seller_name=payload.seller_name.strip(),
        seller_address=payload.seller_address.strip(),
        seller_phone=payload.seller_phone.strip(),
        seller_gstin=(payload.seller_gstin or "").strip() or None,
        seller_dl_numbers=payload.seller_dl_numbers.strip(),
        pharmacist_name=payload.pharmacist_name.strip(),
        pharmacist_qualification=payload.pharmacist_qualification.strip(),
        buyer_gstin=(payload.buyer_gstin or "").strip() or None,
        bill_date=bill_date,
        cases=payload.cases,
        tax_mode=payload.tax_mode,
        is_igst=payload.is_igst,
        cr_dr_note=q2(payload.cr_dr_note),
        round_off=q2(payload.round_off),
        payment_method=payload.payment_method,
        status="draft",
        created_by_user_id=user.id,
    )
    db.add(bill)
    subtotal = total_discount = sgst_payable = cgst_payable = igst_payable = Decimal("0.00")
    try:
        db.flush()
        for idx, line in enumerate(payload.items, start=1):
            batch = db.get(Batch, line.batch_id)
            if batch is None:
                raise HTTPException(status_code=404, detail=f"Batch ID {line.batch_id} not found.")
            medicine = db.get(Medicine, batch.medicine_id)
            if medicine is None:
                raise HTTPException(status_code=409, detail="The selected batch has no medicine record.")
            rate = line.rate if line.rate is not None else as_decimal(batch.rate, medicine.price)
            mrp = as_decimal(batch.mrp, medicine.price)
            sgst_pct = line.sgst_percent if line.sgst_percent is not None else as_decimal(batch.sgst_percent)
            cgst_pct = line.cgst_percent if line.cgst_percent is not None else as_decimal(batch.cgst_percent)
            igst_pct = line.igst_percent if line.igst_percent is not None else Decimal("0.00")
            calc = _compute_line_amounts(
                line.qty, rate, line.dis_percent, sgst_pct, cgst_pct, igst_pct,
                tax_mode=payload.tax_mode, is_igst=payload.is_igst,
            )
            subtotal += calc["taxable"]
            total_discount += calc["discount"]
            sgst_payable += calc["sgst"]
            cgst_payable += calc["cgst"]
            igst_payable += calc["igst"]
            bill.items.append(BillItem(
                bill_id=bill.id, sno=idx, batch_id=batch.id, product_name=medicine.name,
                o_mrp=as_decimal(batch.o_mrp), hsn=batch.hsn or "",
                batch_no=batch.batch_no, exp_date=expiry_label(batch.expiry_date),
                qty=line.qty, free_qty=line.free_qty, mrp=mrp, rate=rate,
                dis_percent=line.dis_percent,
                sgst_percent=calc["sgst_percent"], cgst_percent=calc["cgst_percent"],
                igst_percent=calc["igst_percent"], amount=calc["taxable"],
            ))
        bill.subtotal = q2(subtotal)
        bill.total_discount = q2(total_discount)
        bill.sgst_payable = q2(sgst_payable)
        bill.cgst_payable = q2(cgst_payable)
        bill.igst_payable = q2(igst_payable)
        bill.grand_total = q2(subtotal + sgst_payable + cgst_payable + igst_payable + bill.cr_dr_note + bill.round_off)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="That invoice or draft number already exists.") from exc
    return bill_response(_load_full_bill(db, bill.id))


@router.delete("/bills/{bill_id}/draft", status_code=status.HTTP_204_NO_CONTENT)
def delete_draft_bill(bill_id: int, db: Session = Depends(get_db)):
    bill = _load_full_bill(db, bill_id, lock=True)
    if bill is None:
        raise HTTPException(status_code=404, detail="Draft not found.")
    if bill.status != "draft":
        raise HTTPException(status_code=409, detail="Only held draft bills can be deleted.")
    db.delete(bill)
    db.commit()


def _resolve_bill_customer(db: Session, payload: BillCreate) -> tuple[Customer | None, str | None]:
    if payload.customer_id is not None:
        cust = db.get(Customer, payload.customer_id)
        if cust is None:
            raise HTTPException(status_code=404, detail="Selected customer not found.")
        return cust, cust.name
    cleaned_name = (payload.customer_name or "").strip()
    if not cleaned_name:
        return None, None
    cleaned_phone = (payload.customer_phone or "").strip() or None
    if cleaned_phone:
        existing = db.scalar(select(Customer).where(Customer.phone == cleaned_phone).limit(1))
        if existing:
            return existing, existing.name
    cust = Customer(
        name=cleaned_name,
        phone=cleaned_phone,
        address=(payload.customer_address or "").strip() or None,
        gstin=(payload.buyer_gstin or "").strip() or None,
    )
    db.add(cust)
    db.flush()
    return cust, cust.name


@router.post("/bills", response_model=BillResponse, status_code=status.HTTP_201_CREATED)
def create_bill_and_deduct_stock(payload: BillCreate, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    today = store_today()
    bill_date = payload.bill_date or today
    invoice_no = payload.invoice_no.strip()
    if not invoice_no:
        raise HTTPException(status_code=422, detail="Enter an invoice number.")
    if payload.draft_bill_id is not None:
        draft = _load_full_bill(db, payload.draft_bill_id, lock=True)
        if draft is None or draft.status != "draft":
            raise HTTPException(status_code=404, detail="Held draft bill not found.")
        db.delete(draft)
        db.flush()
    if db.scalar(select(Bill.id).where(func.lower(func.trim(Bill.invoice_no)) == invoice_no.casefold())):
        raise HTTPException(status_code=409, detail="That invoice number already exists. Enter a unique number.")

    customer, customer_snapshot = _resolve_bill_customer(db, payload)
    doctor_name = (payload.doctor_name or "").strip() or None
    if payload.payment_method == "credit" and customer is None:
        raise HTTPException(status_code=422, detail="Select or enter a Customer Name for Credit (Udhaar) bills.")

    bill = Bill(
        invoice_no=invoice_no,
        seller_name=payload.seller_name.strip(), seller_address=payload.seller_address.strip(),
        seller_phone=payload.seller_phone.strip(),
        seller_gstin=(payload.seller_gstin or "").strip() or None,
        seller_dl_numbers=payload.seller_dl_numbers.strip(),
        pharmacist_name=payload.pharmacist_name.strip(),
        pharmacist_qualification=payload.pharmacist_qualification.strip(),
        customer_id=customer.id if customer else None,
        customer_name_snapshot=customer_snapshot,
        doctor_name=doctor_name,
        buyer_gstin=(payload.buyer_gstin or "").strip() or None,
        bill_date=bill_date,
        cases=payload.cases,
        tax_mode=payload.tax_mode,
        is_igst=payload.is_igst,
        cr_dr_note=q2(payload.cr_dr_note),
        round_off=q2(payload.round_off),
        payment_method=payload.payment_method,
        status="completed",
        created_by_user_id=user.id,
    )
    db.add(bill)
    subtotal = total_discount = sgst_payable = cgst_payable = igst_payable = Decimal("0.00")
    triggered_alerts: list[StockNotification] = []
    try:
        db.flush()
        for idx, line in enumerate(payload.items, start=1):
            batch = db.scalar(select(Batch).where(Batch.id == line.batch_id).with_for_update())
            if batch is None:
                raise HTTPException(status_code=404, detail=f"Batch ID {line.batch_id} not found.")
            if batch.expiry_date < today:
                raise HTTPException(status_code=409, detail=f"Batch {batch.batch_no} is expired and cannot be sold.")
            medicine = db.get(Medicine, batch.medicine_id)
            if medicine is None:
                raise HTTPException(status_code=409, detail="The selected batch has no medicine record.")
            if medicine.schedule_type in ("H1", "X") and (not customer_snapshot or not doctor_name):
                raise HTTPException(
                    status_code=422,
                    detail=f"Schedule {medicine.schedule_type} medicine ({medicine.name}) requires Customer Name and Prescribed By (Doctor).",
                )
            quantity_to_deduct = line.qty + line.free_qty
            if batch.quantity < quantity_to_deduct:
                raise HTTPException(status_code=409, detail=(
                    f"Insufficient stock for {medicine.name} (batch {batch.batch_no}). "
                    f"Available: {batch.quantity}, requested: {quantity_to_deduct}."))

            old_product_stock = db.scalar(select(func.coalesce(func.sum(Batch.quantity), 0)).where(
                Batch.medicine_id == medicine.id, Batch.expiry_date >= today)) or 0
            rate = line.rate if line.rate is not None else as_decimal(batch.rate, medicine.price)
            mrp = as_decimal(batch.mrp, medicine.price)
            sgst_percent = line.sgst_percent if line.sgst_percent is not None else as_decimal(batch.sgst_percent)
            cgst_percent = line.cgst_percent if line.cgst_percent is not None else as_decimal(batch.cgst_percent)
            igst_percent = line.igst_percent if line.igst_percent is not None else Decimal("0.00")
            calc = _compute_line_amounts(
                line.qty, rate, line.dis_percent, sgst_percent, cgst_percent, igst_percent,
                tax_mode=payload.tax_mode, is_igst=payload.is_igst,
            )
            subtotal += calc["taxable"]
            total_discount += calc["discount"]
            sgst_payable += calc["sgst"]
            cgst_payable += calc["cgst"]
            igst_payable += calc["igst"]

            batch.quantity -= quantity_to_deduct
            db.add(StockMovement(batch_id=batch.id, movement_type="sale", quantity_delta=-quantity_to_deduct,
                                 reason="Stock sold", reference=bill.invoice_no, user_id=user.id))
            item = BillItem(
                bill_id=bill.id, sno=idx, batch_id=batch.id, product_name=medicine.name,
                o_mrp=as_decimal(batch.o_mrp), hsn=batch.hsn or "",
                batch_no=batch.batch_no, exp_date=expiry_label(batch.expiry_date),
                qty=line.qty, free_qty=line.free_qty, mrp=mrp, rate=rate,
                dis_percent=line.dis_percent,
                sgst_percent=calc["sgst_percent"], cgst_percent=calc["cgst_percent"],
                igst_percent=calc["igst_percent"], amount=calc["taxable"],
            )
            bill.items.append(item)
            db.flush()

            new_product_stock = db.scalar(select(func.coalesce(func.sum(Batch.quantity), 0)).where(
                Batch.medicine_id == medicine.id, Batch.expiry_date >= today)) or 0
            if old_product_stock > medicine.threshold_qty >= new_product_stock:
                triggered_alerts.append(StockNotification(
                    batch_id=batch.id, product_name=medicine.name, batch_no=batch.batch_no,
                    remaining_qty=int(new_product_stock), threshold_qty=medicine.threshold_qty,
                    message=f"Restock alert: {medicine.name} has {new_product_stock} unexpired units (threshold {medicine.threshold_qty}).",
                ))

        bill.subtotal = q2(subtotal)
        bill.total_discount = q2(total_discount)
        bill.sgst_payable = q2(sgst_payable)
        bill.cgst_payable = q2(cgst_payable)
        bill.igst_payable = q2(igst_payable)
        bill.grand_total = q2(subtotal + sgst_payable + cgst_payable + igst_payable + bill.cr_dr_note + bill.round_off)
        if payload.payment_method == "credit":
            paid = q2(min(bill.grand_total, max(Decimal("0.00"), payload.amount_paid or Decimal("0.00"))))
            bill.amount_paid = paid
            bill.balance_due = q2(bill.grand_total - paid)
        else:
            bill.amount_paid = bill.grand_total
            bill.balance_due = Decimal("0.00")
        db.add_all(triggered_alerts)

        db.commit()
        for alert in triggered_alerts:
            db.refresh(alert)
            send_low_stock_alert(db, alert)
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="That invoice number already exists. Enter a unique number.") from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not save bill; no stock was changed.") from exc

    return bill_response(_load_full_bill(db, bill.id), triggered_alerts)


@router.get("/notifications", response_model=list[StockAlertOut])
def get_restock_notifications(unread_only: bool = True, db: Session = Depends(get_db)):
    query = select(StockNotification)
    if unread_only:
        query = query.where(StockNotification.is_read.is_(False))
    return db.scalars(query.order_by(StockNotification.created_at.desc()).limit(50)).all()


@router.patch("/notifications/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_notification_read(notification_id: int, db: Session = Depends(get_db)):
    alert = db.get(StockNotification, notification_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    alert.is_read = True
    db.commit()
