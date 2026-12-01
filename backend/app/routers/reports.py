import csv
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.auth import require_admin
from app.billing_models import Bill, BillItem, BillReturn, BillReturnItem
from app.db import get_db
from app.models import Batch, Medicine, User
from app.services.inventory import stock_rows
from app.time_utils import store_today

router = APIRouter(prefix="/reports", tags=["reports"])


def q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _date_window(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    today = store_today()
    start = date_from or today.replace(day=1)
    end = date_to or today
    if start > end:
        raise HTTPException(422, "Start date must be on or before end date.")
    return start, end


@router.get("/sales-summary")
def sales_summary_report(
    date_from: date | None = None,
    date_to: date | None = None,
    format: str = Query(default="json"),
    db: Session = Depends(get_db),
):
    start, end = _date_window(date_from, date_to)
    bills = db.scalars(
        select(Bill)
        .options(selectinload(Bill.returns))
        .where(Bill.status == "completed", Bill.bill_date >= start, Bill.bill_date <= end)
        .order_by(Bill.bill_date.desc(), Bill.id.desc())
    ).all()

    by_method = {"cash": Decimal("0.00"), "upi": Decimal("0.00"), "card": Decimal("0.00"), "credit": Decimal("0.00")}
    gross_billed = Decimal("0.00")
    total_refunds = Decimal("0.00")
    rows = []

    for b in bills:
        refunded = q2(sum((r.refund_amount for r in b.returns), Decimal("0.00")))
        net = q2(b.grand_total - refunded)
        gross_billed += b.grand_total
        total_refunds += refunded
        key = b.payment_method or "cash"
        by_method[key] = q2(by_method.get(key, Decimal("0.00")) + net)
        rows.append({
            "id": b.id,
            "invoice_no": b.invoice_no,
            "bill_date": b.bill_date.isoformat(),
            "customer_name": b.customer_name_snapshot or "Walk-in",
            "payment_method": key,
            "subtotal": float(b.subtotal),
            "tax_total": float(q2(b.sgst_payable + b.cgst_payable + b.igst_payable)),
            "grand_total": float(b.grand_total),
            "refunded": float(refunded),
            "net_total": float(net),
        })

    if format == "csv":
        buf = StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Invoice No", "Date", "Customer", "Method", "Taxable", "GST", "Grand Total", "Refunded", "Net Total"])
        for r in rows:
            writer.writerow([r["invoice_no"], r["bill_date"], r["customer_name"], r["payment_method"], r["subtotal"], r["tax_total"], r["grand_total"], r["refunded"], r["net_total"]])
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=sales_{start}_{end}.csv"})

    return {
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "bill_count": len(rows),
        "gross_billed": float(q2(gross_billed)),
        "total_refunds": float(q2(total_refunds)),
        "net_sales": float(q2(gross_billed - total_refunds)),
        "by_method": {k: float(v) for k, v in by_method.items()},
        "bills": rows,
    }


@router.get("/profit-margin")
def profit_margin_report(
    date_from: date | None = None,
    date_to: date | None = None,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    start, end = _date_window(date_from, date_to)
    stmt = (
        select(BillItem, Batch.purchase_rate)
        .join(Bill, Bill.id == BillItem.bill_id)
        .join(Batch, Batch.id == BillItem.batch_id)
        .where(Bill.status == "completed", Bill.bill_date >= start, Bill.bill_date <= end)
    )
    items = db.execute(stmt).all()
    ret_rows = db.execute(
        select(BillReturnItem.bill_item_id, func.coalesce(func.sum(BillReturnItem.qty), 0))
        .join(BillReturn, BillReturn.id == BillReturnItem.return_id)
        .join(Bill, Bill.id == BillReturn.bill_id)
        .where(Bill.status == "completed", Bill.bill_date >= start, Bill.bill_date <= end)
        .group_by(BillReturnItem.bill_item_id)
    ).all()
    returned_by_item = {bid: int(q) for bid, q in ret_rows}

    total_revenue = Decimal("0.00")
    total_cost = Decimal("0.00")
    missing_cost_lines = 0
    by_med: dict[str, dict] = {}

    for item, purchase_rate in items:
        ret_q = returned_by_item.get(item.id, 0)
        net_qty = max(0, item.qty - ret_q)
        ratio = Decimal(net_qty) / Decimal(item.qty) if item.qty > 0 else Decimal("0")
        rev = q2(item.amount * ratio)
        total_revenue += rev
        entry = by_med.setdefault(item.product_name, {"name": item.product_name, "qty": 0, "revenue": Decimal("0"), "cost": Decimal("0"), "has_cost": True})
        entry["qty"] += net_qty
        entry["revenue"] += rev
        if purchase_rate is None:
            missing_cost_lines += 1
            entry["has_cost"] = False
        else:
            line_cost = q2(Decimal(str(purchase_rate)) * Decimal(net_qty + item.free_qty))
            total_cost += line_cost
            entry["cost"] += line_cost

    gross_profit = q2(total_revenue - total_cost)
    margin_pct = float(q2((gross_profit / total_revenue) * Decimal("100"))) if total_revenue > 0 else 0.0
    med_rows = [
        {
            "name": v["name"],
            "qty": v["qty"],
            "revenue": float(q2(v["revenue"])),
            "cost": float(q2(v["cost"])),
            "profit": float(q2(v["revenue"] - v["cost"])),
            "has_cost": v["has_cost"],
        }
        for v in sorted(by_med.values(), key=lambda x: x["revenue"] - x["cost"], reverse=True)
    ]
    return {
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "net_taxable_revenue": float(q2(total_revenue)),
        "known_cogs": float(q2(total_cost)),
        "gross_profit": float(gross_profit),
        "margin_percent": margin_pct,
        "missing_cost_lines": missing_cost_lines,
        "items": med_rows[:100],
    }


@router.get("/valuation")
def inventory_valuation_report(dead_days: int = Query(default=90, ge=7, le=365), db: Session = Depends(get_db)):
    today = store_today()
    batches = db.execute(select(Batch, Medicine).join(Medicine, Medicine.id == Batch.medicine_id).where(Batch.quantity > 0)).all()
    sold_since = today - timedelta(days=dead_days)
    active_med_ids = set(
        db.scalars(
            select(Batch.medicine_id)
            .join(BillItem, BillItem.batch_id == Batch.id)
            .join(Bill, Bill.id == BillItem.bill_id)
            .where(Bill.status == "completed", Bill.bill_date >= sold_since)
            .distinct()
        ).all()
    )

    cost_val = Decimal("0.00")
    sale_val = Decimal("0.00")
    mrp_val = Decimal("0.00")
    expired_loss_val = Decimal("0.00")
    expired_units = 0
    dead_stock = []

    for b, m in batches:
        qty = Decimal(b.quantity)
        unit_cost = Decimal(str(b.purchase_rate if b.purchase_rate is not None else (b.rate if b.rate is not None else m.price)))
        unit_sale = Decimal(str(b.rate if b.rate is not None else m.price))
        unit_mrp = Decimal(str(b.mrp if b.mrp is not None else m.price))
        if b.expiry_date < today:
            expired_units += b.quantity
            expired_loss_val += q2(qty * unit_cost)
        else:
            cost_val += q2(qty * unit_cost)
            sale_val += q2(qty * unit_sale)
            mrp_val += q2(qty * unit_mrp)
            if m.id not in active_med_ids:
                dead_stock.append({
                    "medicine": m.name,
                    "batch_no": b.batch_no,
                    "expiry_date": b.expiry_date.isoformat(),
                    "quantity": b.quantity,
                    "cost_value": float(q2(qty * unit_cost)),
                })

    return {
        "active_cost_value": float(q2(cost_val)),
        "active_sale_value": float(q2(sale_val)),
        "active_mrp_value": float(q2(mrp_val)),
        "expired_units": expired_units,
        "expired_loss_value": float(q2(expired_loss_val)),
        "dead_stock_days": dead_days,
        "dead_stock": dead_stock[:100],
    }


@router.get("/gst")
def gst_hsn_report(
    date_from: date | None = None,
    date_to: date | None = None,
    format: str = Query(default="json"),
    db: Session = Depends(get_db),
):
    start, end = _date_window(date_from, date_to)
    items = db.execute(
        select(BillItem, Bill.is_igst, Bill.buyer_gstin)
        .join(Bill, Bill.id == BillItem.bill_id)
        .where(Bill.status == "completed", Bill.bill_date >= start, Bill.bill_date <= end)
    ).all()

    hsn_map: dict[tuple[str, str], dict] = {}
    b2b_total = Decimal("0.00")
    b2c_total = Decimal("0.00")

    for item, is_igst, buyer_gstin in items:
        rate_pct = item.igst_percent if is_igst else (item.sgst_percent + item.cgst_percent)
        hsn_code = (item.hsn or "UNSPECIFIED").strip() or "UNSPECIFIED"
        key = (hsn_code, f"{q2(rate_pct)}")
        sgst = q2(item.amount * item.sgst_percent / Decimal("100"))
        cgst = q2(item.amount * item.cgst_percent / Decimal("100"))
        igst = q2(item.amount * item.igst_percent / Decimal("100"))
        line_total = q2(item.amount + sgst + cgst + igst)
        if buyer_gstin:
            b2b_total += line_total
        else:
            b2c_total += line_total
        bucket = hsn_map.setdefault(key, {
            "hsn": hsn_code,
            "gst_rate": float(q2(rate_pct)),
            "qty": 0,
            "taxable_value": Decimal("0.00"),
            "sgst": Decimal("0.00"),
            "cgst": Decimal("0.00"),
            "igst": Decimal("0.00"),
        })
        bucket["qty"] += item.qty
        bucket["taxable_value"] += item.amount
        bucket["sgst"] += sgst
        bucket["cgst"] += cgst
        bucket["igst"] += igst

    rows = [
        {
            "hsn": v["hsn"],
            "gst_rate": v["gst_rate"],
            "qty": v["qty"],
            "taxable_value": float(q2(v["taxable_value"])),
            "sgst": float(q2(v["sgst"])),
            "cgst": float(q2(v["cgst"])),
            "igst": float(q2(v["igst"])),
            "total_tax": float(q2(v["sgst"] + v["cgst"] + v["igst"])),
        }
        for v in sorted(hsn_map.values(), key=lambda x: (x["hsn"], x["gst_rate"]))
    ]

    if format == "csv":
        buf = StringIO()
        writer = csv.writer(buf)
        writer.writerow(["HSN", "GST Rate %", "Qty", "Taxable Value", "SGST", "CGST", "IGST", "Total Tax"])
        for r in rows:
            writer.writerow([r["hsn"], r["gst_rate"], r["qty"], r["taxable_value"], r["sgst"], r["cgst"], r["igst"], r["total_tax"]])
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=gstr1_hsn_{start}_{end}.csv"})

    return {
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "b2b_total": float(q2(b2b_total)),
        "b2c_total": float(q2(b2c_total)),
        "hsn_summary": rows,
    }


@router.get("/reorder-plan")
def bulk_reorder_plan(
    days: int = Query(default=14, ge=1, le=90),
    cover_days: int = Query(default=30, ge=7, le=180),
    db: Session = Depends(get_db),
):
    since = store_today() - timedelta(days=days)
    sold_rows = db.execute(
        select(Batch.medicine_id, func.coalesce(func.sum(BillItem.qty), 0))
        .join(BillItem, BillItem.batch_id == Batch.id)
        .join(Bill, Bill.id == BillItem.bill_id)
        .where(Bill.status == "completed", Bill.bill_date >= since)
        .group_by(Batch.medicine_id)
    ).all()
    sold_map = {mid: int(q) for mid, q in sold_rows}

    plan = []
    for row in stock_rows(db):
        sold = sold_map.get(row["id"], 0)
        avg_daily = sold / days
        target = round(avg_daily * cover_days) + row["threshold_qty"]
        suggested = max(0, target - row["quantity"])
        if row["low_stock"] or suggested > 0:
            days_cover = round(row["quantity"] / avg_daily, 1) if avg_daily > 0 else (999.0 if row["quantity"] > 0 else 0.0)
            plan.append({
                "medicine_id": row["id"],
                "name": row["name"],
                "current_stock": row["quantity"],
                "threshold_qty": row["threshold_qty"],
                "sold_window": sold,
                "avg_daily": round(avg_daily, 2),
                "days_of_cover": days_cover,
                "suggested_reorder_units": suggested if suggested > 0 else max(10, row["threshold_qty"] * 2 - row["quantity"]),
            })
    plan.sort(key=lambda r: (r["days_of_cover"], -r["suggested_reorder_units"]))
    return plan
