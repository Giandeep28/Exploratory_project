from datetime import timedelta

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.billing_models import BillItem
from app.models import Batch, Medicine
from app.time_utils import store_today


def available_quantity(db: Session, medicine_id: int) -> int:
    return db.scalar(select(func.coalesce(func.sum(Batch.quantity), 0)).where(
        Batch.medicine_id == medicine_id, Batch.expiry_date >= store_today())) or 0


def stock_rows(
    db: Session,
    search: str = "",
    offset: int = 0,
    limit: int | None = None,
    status_filter: str = "",
    category: str = "",
    sort_by: str = "name",
    sort_dir: str = "asc",
    return_total: bool = False,
):
    today = store_today()
    near_cutoff = today + timedelta(days=30)
    valid_qty = func.coalesce(func.sum(case((Batch.expiry_date >= today, Batch.quantity), else_=0)), 0)
    expired_qty = func.coalesce(func.sum(case((Batch.expiry_date < today, Batch.quantity), else_=0)), 0)
    near_qty = func.coalesce(
        func.sum(case(((Batch.expiry_date >= today) & (Batch.expiry_date <= near_cutoff), Batch.quantity), else_=0)),
        0,
    )
    query = select(Medicine, valid_qty, expired_qty, near_qty).outerjoin(Batch)
    if search.strip():
        needle = f"%{search.strip()}%"
        query = query.where(or_(
            Medicine.name.ilike(needle),
            Medicine.company.ilike(needle),
            Medicine.brand_name.ilike(needle),
            Medicine.generic_salt.ilike(needle),
            Medicine.barcode.ilike(needle),
            Batch.shelf_section.ilike(needle),
        ))
    if category.strip():
        query = query.where(func.lower(func.trim(Medicine.category)) == category.strip().casefold())
    query = query.group_by(Medicine.id)

    if status_filter == "low_stock":
        query = query.having(valid_qty <= Medicine.threshold_qty)
    elif status_filter == "out_of_stock":
        query = query.having(valid_qty == 0)
    elif status_filter == "near_expiry":
        query = query.having(near_qty > 0)
    elif status_filter == "expired":
        query = query.having(expired_qty > 0)

    total = None
    if return_total:
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0

    sort_map = {
        "name": Medicine.name,
        "price": Medicine.price,
        "quantity": valid_qty,
        "threshold": Medicine.threshold_qty,
    }
    sort_expr = sort_map.get(sort_by, Medicine.name)
    query = query.order_by(sort_expr.desc() if sort_dir == "desc" else sort_expr.asc(), Medicine.name.asc())
    query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)

    rows = db.execute(query).all()
    billed_ids = set(db.scalars(select(Batch.medicine_id).join(BillItem, BillItem.batch_id == Batch.id).distinct()).all())

    med_ids = [m.id for m, *_ in rows]
    shelves_by_med: dict[int, list[str]] = {}
    if med_ids:
        shelf_rows = db.execute(
            select(Batch.medicine_id, Batch.shelf_section)
            .where(Batch.medicine_id.in_(med_ids), Batch.shelf_section.is_not(None), Batch.shelf_section != "")
            .distinct()
        ).all()
        for mid, shelf in shelf_rows:
            shelves_by_med.setdefault(mid, []).append(shelf)

    items = [{
        "id": m.id,
        "name": m.name,
        "brand_name": m.brand_name,
        "generic_salt": m.generic_salt,
        "power_or_volume": m.power_or_volume,
        "category": m.category,
        "schedule_type": m.schedule_type,
        "barcode": m.barcode,
        "company": m.company,
        "price": float(m.price),
        "threshold_qty": m.threshold_qty,
        "quantity": int(qty),
        "expired_quantity": int(exp_qty),
        "near_expiry_quantity": int(nr_qty),
        "shelves": shelves_by_med.get(m.id, []),
        "low_stock": int(qty) <= m.threshold_qty,
        "has_sales": m.id in billed_ids,
    } for m, qty, exp_qty, nr_qty in rows]

    return (items, total) if return_total else items


def sell_from_batches(db: Session, medicine_id: int, quantity: int) -> None:
    batches = db.scalars(select(Batch).where(Batch.medicine_id == medicine_id,
        Batch.quantity > 0, Batch.expiry_date >= store_today()).order_by(Batch.expiry_date)
        .with_for_update()).all()
    available = sum(b.quantity for b in batches)
    if available < quantity:
        raise ValueError(f"Insufficient unexpired stock: {available} available")
    remaining = quantity
    for batch in batches:
        taken = min(batch.quantity, remaining)
        batch.quantity -= taken
        remaining -= taken
        if remaining == 0:
            break
