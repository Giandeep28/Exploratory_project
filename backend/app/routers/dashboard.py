from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.billing_models import Bill, BillItem, BillReturn
from app.models import Batch, Medicine
from app.services.inventory import stock_rows
from app.time_utils import store_today, utc_now

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard/summary")
def summary(expiry_window_days: int = Query(90, ge=0, le=365), db: Session = Depends(get_db)):
    today = store_today()
    stock = stock_rows(db)
    near = db.scalar(select(func.count(Batch.id)).where(Batch.quantity > 0,
        Batch.expiry_date >= today, Batch.expiry_date <= today + timedelta(days=expiry_window_days))) or 0
    expired = db.scalar(select(func.count(Batch.id)).where(Batch.quantity > 0, Batch.expiry_date < today)) or 0
    sales_total = db.scalar(select(func.coalesce(func.sum(Bill.grand_total), 0)).where(
        Bill.bill_date == today, Bill.status == "completed")) or 0
    refunds_today = db.scalar(select(func.coalesce(func.sum(BillReturn.refund_amount), 0))
        .join(Bill, Bill.id == BillReturn.bill_id)
        .where(Bill.bill_date == today, Bill.status == "completed")) or 0
    method_rows = db.execute(select(Bill.payment_method, func.coalesce(func.sum(Bill.grand_total), 0))
        .where(Bill.bill_date == today, Bill.status == "completed")
        .group_by(Bill.payment_method)).all()
    refund_rows = db.execute(select(Bill.payment_method, func.coalesce(func.sum(BillReturn.refund_amount), 0))
        .join(Bill, Bill.id == BillReturn.bill_id)
        .where(Bill.bill_date == today, Bill.status == "completed")
        .group_by(Bill.payment_method)).all()
    by_method = {"cash": 0.0, "upi": 0.0, "card": 0.0, "credit": 0.0}
    for method, total in method_rows:
        by_method[method or "cash"] = round(float(total), 2)
    for method, ref_total in refund_rows:
        key = method or "cash"
        by_method[key] = round(by_method.get(key, 0.0) - float(ref_total), 2)
    return {"medicine_count": len(stock), "low_stock_count": sum(x["low_stock"] for x in stock),
            "near_expiry_batches": near, "expired_batches": expired,
            "sales_today": round(float(sales_total) - float(refunds_today), 2),
            "sales_by_method": by_method}


@router.get("/dashboard/attention")
def attention(expiry_window_days: int = Query(30, ge=1, le=180), db: Session = Depends(get_db)):
    today = store_today()
    cutoff = today + timedelta(days=expiry_window_days)
    expiring = db.execute(select(Batch, Medicine).join(Medicine, Medicine.id == Batch.medicine_id)
        .where(Batch.quantity > 0, Batch.expiry_date >= today, Batch.expiry_date <= cutoff)
        .order_by(Batch.expiry_date, Medicine.name).limit(20)).all()
    expired = db.execute(select(Batch, Medicine).join(Medicine, Medicine.id == Batch.medicine_id)
        .where(Batch.quantity > 0, Batch.expiry_date < today)
        .order_by(Batch.expiry_date, Medicine.name).limit(20)).all()
    return {
        "near_expiry": [{"batch_id": b.id, "medicine": m.name, "batch_no": b.batch_no,
                         "expiry_date": b.expiry_date, "quantity": b.quantity} for b, m in expiring],
        "expired": [{"batch_id": b.id, "medicine": m.name, "batch_no": b.batch_no,
                     "expiry_date": b.expiry_date, "quantity": b.quantity} for b, m in expired],
    }


@router.get("/reports/top-medicines")
def top_medicines(days: int = Query(30, ge=1, le=3650), db: Session = Depends(get_db)):
    rows = db.execute(select(Medicine.id, Medicine.name, func.sum(BillItem.qty).label("units"))
        .join(Batch, Batch.medicine_id == Medicine.id).join(BillItem, BillItem.batch_id == Batch.id)
        .join(Bill, Bill.id == BillItem.bill_id)
        .where(Bill.created_at >= utc_now() - timedelta(days=days), Bill.status == "completed")
        .group_by(Medicine.id, Medicine.name).order_by(func.sum(BillItem.qty).desc()).limit(5)).all()
    return [{"medicine_id": r.id, "name": r.name, "units": int(r.units)} for r in rows]


@router.get("/forecast/{medicine_id}")
def forecast(medicine_id: int, db: Session = Depends(get_db)):
    medicine = db.get(Medicine, medicine_id)
    if not medicine:
        raise HTTPException(404, "Medicine not found")
    since = utc_now() - timedelta(days=14)
    units = db.scalar(select(func.coalesce(func.sum(BillItem.qty), 0))
        .join(Bill, Bill.id == BillItem.bill_id).join(Batch, Batch.id == BillItem.batch_id)
        .where(Batch.medicine_id == medicine_id, Bill.created_at >= since, Bill.status == "completed")) or 0
    average_daily = float(units) / 14
    demand = round(average_daily * 30)
    current_stock = sum(row["quantity"] for row in stock_rows(db) if row["id"] == medicine_id)
    return {"medicine_id": medicine_id, "method": "14-day average", "avg_daily_units": round(average_daily, 2),
        "forecast_30_day_units": demand, "current_stock": current_stock,
        "suggested_reorder_units": max(0, demand + medicine.threshold_qty - current_stock)}
