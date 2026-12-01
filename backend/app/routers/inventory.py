from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Batch, Medicine
from app.billing_models import BillItem, StockNotification
from app.auth import require_admin, require_auth, require_manager_or_admin
from app.models import StockMovement, User
from app.schemas import BatchIn, BatchOut, BatchUpdate, MedicineIn, MedicineOut, MedicineUpdate, StockAdjustmentIn
from app.services.inventory import stock_rows
from app.services.notifications import send_low_stock_alert
from app.time_utils import store_today

router = APIRouter(tags=["inventory"])


@router.get("/medicines", response_model=list[MedicineOut])
def list_medicines(response: Response,
                   search: str = Query(default="", max_length=120),
                   offset: int = Query(default=0, ge=0),
                   limit: int = Query(default=500, ge=1, le=2000),
                   db: Session = Depends(get_db)):
    query = select(Medicine)
    if search.strip():
        needle = f"%{search.strip()}%"
        query = query.where(or_(
            Medicine.name.ilike(needle),
            Medicine.brand_name.ilike(needle),
            Medicine.generic_salt.ilike(needle),
            Medicine.company.ilike(needle),
            Medicine.barcode.ilike(needle),
        ))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    response.headers["X-Total-Count"] = str(total)
    return db.scalars(query.order_by(Medicine.name).offset(offset).limit(limit)).all()


@router.get("/medicines/barcode/{barcode}", response_model=MedicineOut)
def find_barcode(barcode: str, db: Session = Depends(get_db)):
    medicine = db.scalar(select(Medicine).where(Medicine.barcode == barcode))
    if not medicine:
        raise HTTPException(404, "Barcode not found")
    return medicine


@router.post("/medicines", response_model=MedicineOut, status_code=201)
def create_medicine(payload: MedicineIn, _mgr: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    values = payload.model_dump()
    values["name"] = values["name"].strip()
    if not values["name"]:
        raise HTTPException(422, "Medicine name cannot be blank")
    if db.scalar(select(Medicine.id).where(func.lower(func.trim(Medicine.name)) == values["name"].casefold())):
        raise HTTPException(409, "A medicine with this name already exists")
    medicine = Medicine(**values)
    db.add(medicine)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Medicine name or barcode already exists") from exc
    db.refresh(medicine)
    return medicine


@router.patch("/medicines/{medicine_id}", response_model=MedicineOut)
def update_medicine(medicine_id: int, payload: MedicineUpdate, _mgr: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    medicine = db.get(Medicine, medicine_id)
    if not medicine:
        raise HTTPException(404, "Medicine not found")
    changes = payload.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is not None:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(422, "Medicine name cannot be blank")
        if db.scalar(select(Medicine.id).where(func.lower(func.trim(Medicine.name)) == changes["name"].casefold(), Medicine.id != medicine_id)):
            raise HTTPException(409, "A medicine with this name already exists")
    if any(changes.get(field) is None for field in ("name", "price", "threshold_qty") if field in changes):
        raise HTTPException(422, "Name, price, and threshold cannot be empty")
    for field, value in changes.items():
        setattr(medicine, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Medicine name or barcode already exists") from exc
    db.refresh(medicine)
    return medicine


@router.delete("/medicines/{medicine_id}", status_code=204)
def delete_medicine(medicine_id: int, _admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    medicine = db.get(Medicine, medicine_id)
    if not medicine:
        raise HTTPException(404, "Medicine not found")
    if db.scalar(select(BillItem.id).join(Batch, Batch.id == BillItem.batch_id)
                  .where(Batch.medicine_id == medicine_id).limit(1)):
        raise HTTPException(409, "This medicine has sales history and cannot be deleted")
    batch_ids = db.scalars(select(Batch.id).where(Batch.medicine_id == medicine_id)).all()
    if batch_ids:
        db.execute(delete(StockMovement).where(StockMovement.batch_id.in_(batch_ids)))
        db.execute(delete(StockNotification).where(StockNotification.batch_id.in_(batch_ids)))
    db.delete(medicine)
    db.commit()
    return Response(status_code=204)


@router.patch("/medicines/{medicine_id}/threshold")
def set_threshold(medicine_id: int, threshold_qty: int = Query(ge=0), _mgr: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    medicine = db.get(Medicine, medicine_id)
    if not medicine:
        raise HTTPException(404, "Medicine not found")
    medicine.threshold_qty = threshold_qty
    db.commit()
    return {"id": medicine.id, "threshold_qty": medicine.threshold_qty}


@router.get("/stock")
def get_stock(response: Response,
              search: str = Query(default="", max_length=120),
              status: str = Query(default=""),
              category: str = Query(default=""),
              sort_by: str = Query(default="name"),
              sort_dir: str = Query(default="asc"),
              offset: int = Query(default=0, ge=0),
              limit: int = Query(default=500, ge=1, le=2000),
              db: Session = Depends(get_db)):
    items, total = stock_rows(
        db, search=search, offset=offset, limit=limit,
        status_filter=status, category=category, sort_by=sort_by, sort_dir=sort_dir,
        return_total=True,
    )
    response.headers["X-Total-Count"] = str(total)
    return items


@router.get("/stock/categories")
def list_categories(db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Medicine.category).where(Medicine.category.is_not(None), Medicine.category != "").distinct().order_by(Medicine.category)
    ).all()
    return list(rows)


@router.get("/notifications/summary")
def notification_summary(db: Session = Depends(get_db)):
    today = store_today()
    unread_alerts = db.scalars(
        select(StockNotification).where(StockNotification.is_read.is_(False))
        .order_by(StockNotification.created_at.desc()).limit(30)
    ).all()
    expired_batches = db.scalar(
        select(func.count(Batch.id)).where(Batch.quantity > 0, Batch.expiry_date < today)
    ) or 0
    near_expiry_batches = db.scalar(
        select(func.count(Batch.id)).where(
            Batch.quantity > 0, Batch.expiry_date >= today, Batch.expiry_date <= today + timedelta(days=30)
        )
    ) or 0
    return {
        "unread_count": len(unread_alerts),
        "expired_batches": expired_batches,
        "near_expiry_batches": near_expiry_batches,
        "alerts": [
            {
                "id": a.id, "batch_id": a.batch_id, "product_name": a.product_name,
                "batch_no": a.batch_no, "remaining_qty": a.remaining_qty,
                "threshold_qty": a.threshold_qty, "message": a.message,
                "created_at": a.created_at,
            }
            for a in unread_alerts
        ],
    }


@router.get("/stock/movements")
def recent_stock_movements(offset: int = Query(default=0, ge=0),
                           limit: int = Query(default=50, ge=1, le=200),
                           db: Session = Depends(get_db)):
    rows = db.execute(select(StockMovement, Batch, Medicine, User.username)
        .join(Batch, Batch.id == StockMovement.batch_id)
        .join(Medicine, Medicine.id == Batch.medicine_id)
        .outerjoin(User, User.id == StockMovement.user_id)
        .order_by(StockMovement.created_at.desc(), StockMovement.id.desc()).offset(offset).limit(limit)).all()
    return [{"id": movement.id, "medicine_name": medicine.name, "batch_no": batch.batch_no,
             "movement_type": movement.movement_type, "quantity_delta": movement.quantity_delta,
             "reason": movement.reason, "reference": movement.reference,
             "username": username, "created_at": movement.created_at}
            for movement, batch, medicine, username in rows]


@router.post("/batches", response_model=BatchOut, status_code=201)
def receive_batch(payload: BatchIn, user: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    if not db.get(Medicine, payload.medicine_id):
        raise HTTPException(404, "Medicine not found")
    if payload.manufacturing_date and payload.manufacturing_date > payload.expiry_date:
        raise HTTPException(422, "Manufacturing date must precede expiry date")
    batch = Batch(**payload.model_dump())
    db.add(batch)
    try:
        db.flush()
        db.add(StockMovement(batch_id=batch.id, movement_type="received", quantity_delta=batch.quantity,
                             reason="Stock received", reference=batch.batch_no, user_id=user.id))
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Batch number already exists for this medicine") from exc
    db.refresh(batch)
    return batch


@router.patch("/batches/{batch_id}", response_model=BatchOut)
def update_batch(batch_id: int, payload: BatchUpdate, _mgr: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    batch = db.scalar(select(Batch).where(Batch.id == batch_id).with_for_update())
    if batch is None:
        raise HTTPException(404, "Batch not found")
    changes = payload.model_dump(exclude_unset=True)
    if "batch_no" in changes and changes["batch_no"] is not None:
        changes["batch_no"] = changes["batch_no"].strip()
        if not changes["batch_no"]:
            raise HTTPException(422, "Batch number cannot be blank")
    expiry = changes.get("expiry_date", batch.expiry_date)
    manufacturing = changes.get("manufacturing_date", batch.manufacturing_date)
    if manufacturing and manufacturing > expiry:
        raise HTTPException(422, "Manufacturing date must precede expiry date")
    for field, value in changes.items():
        setattr(batch, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Batch number already exists for this medicine") from exc
    db.refresh(batch)
    return batch


@router.post("/batches/{batch_id}/receive", response_model=BatchOut)
def add_to_existing_batch(batch_id: int, quantity: int = Query(gt=0), user: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    batch = db.scalar(select(Batch).where(Batch.id == batch_id).with_for_update())
    if batch is None:
        raise HTTPException(404, "Batch not found")
    batch.quantity += quantity
    db.add(StockMovement(batch_id=batch.id, movement_type="received", quantity_delta=quantity,
                         reason="Additional stock received", reference=batch.batch_no, user_id=user.id))
    db.commit()
    db.refresh(batch)
    return batch


@router.post("/batches/{batch_id}/adjust", response_model=BatchOut)
def adjust_batch_stock(batch_id: int, payload: StockAdjustmentIn, user: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, "Enter a short reason for the adjustment")
    batch = db.scalar(select(Batch).where(Batch.id == batch_id).with_for_update())
    if batch is None:
        raise HTTPException(404, "Batch not found")
    medicine = db.get(Medicine, batch.medicine_id)
    old_total = db.scalar(select(func.coalesce(func.sum(Batch.quantity), 0)).where(
        Batch.medicine_id == batch.medicine_id, Batch.expiry_date >= store_today())) or 0
    new_quantity = batch.quantity + payload.quantity_delta
    if new_quantity < 0:
        raise HTTPException(409, f"Adjustment would make stock negative. Current quantity: {batch.quantity}.")
    batch.quantity = new_quantity
    db.add(StockMovement(batch_id=batch.id, movement_type="adjustment", quantity_delta=payload.quantity_delta,
                         reason=reason, reference=batch.batch_no, user_id=user.id))
    db.flush()
    new_total = db.scalar(select(func.coalesce(func.sum(Batch.quantity), 0)).where(
        Batch.medicine_id == batch.medicine_id, Batch.expiry_date >= store_today())) or 0
    alert = None
    if medicine and old_total > medicine.threshold_qty >= new_total:
        alert = StockNotification(batch_id=batch.id, product_name=medicine.name, batch_no=batch.batch_no,
            remaining_qty=int(new_total), threshold_qty=medicine.threshold_qty,
            message=f"Restock alert: {medicine.name} has {new_total} unexpired units (threshold {medicine.threshold_qty}).")
        db.add(alert)
    db.commit()
    db.refresh(batch)
    if alert:
        db.refresh(alert)
        send_low_stock_alert(db, alert)
    return batch


@router.get("/batches/{batch_id}/movements")
def batch_movements(batch_id: int, db: Session = Depends(get_db)):
    if db.get(Batch, batch_id) is None:
        raise HTTPException(404, "Batch not found")
    rows = db.scalars(select(StockMovement).where(StockMovement.batch_id == batch_id)
                      .order_by(StockMovement.created_at.desc(), StockMovement.id.desc()).limit(100)).all()
    return [{"id": row.id, "movement_type": row.movement_type, "quantity_delta": row.quantity_delta,
             "reason": row.reason, "reference": row.reference, "created_at": row.created_at}
            for row in rows]


@router.get("/batches", response_model=list[BatchOut])
def list_batches(response: Response,
                 medicine_id: int | None = None,
                 search: str = Query(default="", max_length=120),
                 offset: int = Query(default=0, ge=0),
                 limit: int = Query(default=500, ge=1, le=2000),
                 db: Session = Depends(get_db)):
    query = select(Batch).join(Medicine, Medicine.id == Batch.medicine_id)
    if medicine_id is not None:
        query = query.where(Batch.medicine_id == medicine_id)
    if search.strip():
        needle = f"%{search.strip()}%"
        query = query.where(or_(
            Medicine.name.ilike(needle),
            Batch.batch_no.ilike(needle),
            Batch.shelf_section.ilike(needle),
            Batch.hsn.ilike(needle),
        ))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    response.headers["X-Total-Count"] = str(total)
    return db.scalars(query.order_by(Batch.expiry_date, Batch.batch_no).offset(offset).limit(limit)).all()


@router.delete("/batches/{batch_id}", status_code=204)
def delete_batch(batch_id: int, _admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    batch = db.get(Batch, batch_id)
    if not batch:
        raise HTTPException(404, "Batch not found")
    if db.scalar(select(BillItem.id).where(BillItem.batch_id == batch_id).limit(1)):
        raise HTTPException(409, "This batch has billing history and cannot be deleted. Adjust its quantity instead.")
    db.execute(delete(StockMovement).where(StockMovement.batch_id == batch_id))
    db.execute(delete(StockNotification).where(StockNotification.batch_id == batch_id))
    db.delete(batch)
    db.commit()
    return Response(status_code=204)
