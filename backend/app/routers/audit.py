import json
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.auth import require_admin
from app.billing_models import Bill, BillItem, BillReturn, Customer
from app.db import get_db
from app.models import Batch, Medicine, PurchaseOrder, StockMovement, StoreReminder, StoreSettings, Supplier, User
from app.time_utils import store_today

router = APIRouter(tags=["audit"])


def _json_default(obj):
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    return str(obj)


@router.get("/audit/stock-movements")
def audit_stock_movements(
    search: str = Query(default="", max_length=120),
    movement_type: str = Query(default=""),
    date_from: date | None = None,
    date_to: date | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    stmt = (
        select(StockMovement, Batch, Medicine, User.username)
        .join(Batch, Batch.id == StockMovement.batch_id)
        .join(Medicine, Medicine.id == Batch.medicine_id)
        .outerjoin(User, User.id == StockMovement.user_id)
    )
    if search.strip():
        needle = f"%{search.strip()}%"
        stmt = stmt.where(or_(
            Medicine.name.ilike(needle),
            Batch.batch_no.ilike(needle),
            StockMovement.reason.ilike(needle),
            StockMovement.reference.ilike(needle),
        ))
    if movement_type.strip():
        stmt = stmt.where(StockMovement.movement_type == movement_type.strip())
    if date_from:
        stmt = stmt.where(StockMovement.created_at >= datetime.combine(date_from, datetime.min.time()))
    if date_to:
        stmt = stmt.where(StockMovement.created_at <= datetime.combine(date_to, datetime.max.time()))
    rows = db.execute(stmt.order_by(StockMovement.created_at.desc(), StockMovement.id.desc()).offset(offset).limit(limit)).all()
    return [
        {
            "id": m.id,
            "medicine_name": med.name,
            "batch_no": b.batch_no,
            "movement_type": m.movement_type,
            "quantity_delta": m.quantity_delta,
            "reason": m.reason,
            "reference": m.reference,
            "username": uname or "System/import",
            "created_at": m.created_at,
        }
        for m, b, med, uname in rows
    ]


@router.get("/audit/bills")
def audit_bills(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)):
    creator = aliased(User)
    voider = aliased(User)
    rows = db.execute(
        select(Bill, creator.username, voider.username)
        .outerjoin(creator, creator.id == Bill.created_by_user_id)
        .outerjoin(voider, voider.id == Bill.voided_by_user_id)
        .order_by(Bill.created_at.desc(), Bill.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": b.id,
            "invoice_no": b.invoice_no,
            "bill_date": b.bill_date.isoformat(),
            "status": b.status,
            "payment_method": b.payment_method,
            "grand_total": str(b.grand_total),
            "created_by": c_name or "—",
            "voided_by": v_name or "—",
            "void_reason": b.void_reason,
            "created_at": b.created_at,
        }
        for b, c_name, v_name in rows
    ]


@router.get("/admin/backup/download")
def download_json_backup(_admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    def rows_as_dicts(model):
        cols = [c.name for c in model.__table__.columns]
        return [{c: getattr(r, c) for c in cols} for r in db.scalars(select(model)).all()]

    snapshot = {
        "exported_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "store_settings": rows_as_dicts(StoreSettings),
        "medicines": rows_as_dicts(Medicine),
        "suppliers": rows_as_dicts(Supplier),
        "customers": rows_as_dicts(Customer),
        "batches": rows_as_dicts(Batch),
        "bills": rows_as_dicts(Bill),
        "bill_items": rows_as_dicts(BillItem),
        "bill_returns": rows_as_dicts(BillReturn),
        "purchase_orders": rows_as_dicts(PurchaseOrder),
        "store_reminders": rows_as_dicts(StoreReminder),
        "stock_movements": rows_as_dicts(StockMovement),
    }
    filename = f"shree_shyam_backup_{store_today().isoformat()}.json"
    return Response(
        json.dumps(snapshot, default=_json_default, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
