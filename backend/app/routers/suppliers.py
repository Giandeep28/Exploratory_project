from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import require_admin, require_manager_or_admin
from app.db import get_db
from app.models import Batch, PurchaseInvoice, PurchaseOrder, Supplier, User

router = APIRouter(prefix="/suppliers", tags=["suppliers"])


class SupplierData(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=180)
    gstin: str | None = Field(default=None, max_length=20)
    dl_number: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=255)
    payment_terms_days: int = Field(default=0, ge=0, le=365)


class SupplierOut(SupplierData):
    id: int
    payable_due: Decimal = Decimal("0.00")
    model_config = ConfigDict(from_attributes=True)


@router.get("", response_model=list[SupplierOut])
def list_suppliers(offset: int = Query(default=0, ge=0),
                   limit: int = Query(default=500, ge=1, le=2000),
                   db: Session = Depends(get_db)):
    suppliers = db.scalars(select(Supplier).order_by(Supplier.name).offset(offset).limit(limit)).all()
    if not suppliers:
        return []
    sup_ids = [s.id for s in suppliers]
    due_rows = db.execute(
        select(PurchaseInvoice.supplier_id, func.coalesce(func.sum(PurchaseInvoice.balance_due), 0))
        .where(PurchaseInvoice.supplier_id.in_(sup_ids))
        .group_by(PurchaseInvoice.supplier_id)
    ).all()
    due_map = {sid: Decimal(str(due)).quantize(Decimal("0.01")) for sid, due in due_rows}
    return [
        SupplierOut(
            id=s.id, name=s.name, phone=s.phone, email=s.email,
            gstin=s.gstin, dl_number=s.dl_number, address=s.address,
            payment_terms_days=s.payment_terms_days,
            payable_due=due_map.get(s.id, Decimal("0.00")),
        )
        for s in suppliers
    ]


@router.post("", response_model=SupplierOut, status_code=201)
def add_supplier(payload: SupplierData, _mgr: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    data = payload.model_dump()
    data["name"] = data["name"].strip()
    if not data["name"]:
        raise HTTPException(422, "Supplier name cannot be blank")
    for k in ("phone", "email", "gstin", "dl_number", "address"):
        if isinstance(data[k], str):
            data[k] = data[k].strip() or None
    supplier = Supplier(**data)
    db.add(supplier)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Supplier name already exists") from exc
    db.refresh(supplier)
    return supplier


@router.patch("/{supplier_id}", response_model=SupplierOut)
def update_supplier(supplier_id: int, payload: SupplierData, _mgr: User = Depends(require_manager_or_admin), db: Session = Depends(get_db)):
    supplier = db.get(Supplier, supplier_id)
    if not supplier:
        raise HTTPException(404, "Supplier not found")
    data = payload.model_dump()
    data["name"] = data["name"].strip()
    if not data["name"]:
        raise HTTPException(422, "Supplier name cannot be blank")
    for k, v in data.items():
        if isinstance(v, str):
            v = v.strip() or None
        setattr(supplier, k, v)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Supplier name already exists") from exc
    db.refresh(supplier)
    return supplier


@router.delete("/{supplier_id}", status_code=204)
def delete_supplier(supplier_id: int, _admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    supplier = db.get(Supplier, supplier_id)
    if not supplier:
        raise HTTPException(404, "Supplier not found")
    if db.scalar(select(Batch.id).where(Batch.supplier_id == supplier_id).limit(1)) or db.scalar(
        select(PurchaseOrder.id).where(PurchaseOrder.supplier_id == supplier_id).limit(1)
    ):
        raise HTTPException(409, "This supplier is linked to stock batches or purchase orders and cannot be deleted")
    db.delete(supplier)
    db.commit()
    return Response(status_code=204)
