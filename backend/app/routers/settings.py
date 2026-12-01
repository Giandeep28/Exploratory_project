from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.db import get_db
from app.models import StoreSettings, User

router = APIRouter(prefix="/settings", tags=["settings"])


class StoreSettingsOut(BaseModel):
    store_name: str
    address: str
    phone: str
    gstin: str | None = None
    dl_numbers: str
    pharmacist_name: str
    pharmacist_qualification: str
    default_tax_mode: Literal["exclusive", "inclusive"] = "exclusive"
    default_terms: str | None = "Goods once sold will not be taken back or exchanged.\nAll disputes subject to Dehradun Jurisdiction only."
    invoice_prefix: str
    model_config = ConfigDict(from_attributes=True)


class StoreSettingsUpdate(BaseModel):
    store_name: str | None = Field(default=None, min_length=1, max_length=180)
    address: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, min_length=1, max_length=80)
    gstin: str | None = Field(default=None, max_length=20)
    dl_numbers: str | None = Field(default=None, min_length=1, max_length=160)
    pharmacist_name: str | None = Field(default=None, min_length=1, max_length=120)
    pharmacist_qualification: str | None = Field(default=None, min_length=1, max_length=80)
    default_tax_mode: Literal["exclusive", "inclusive"] | None = None
    default_terms: str | None = None
    invoice_prefix: str | None = Field(default=None, min_length=1, max_length=20)


def get_or_create_store_settings(db: Session) -> StoreSettings:
    """Fetch singleton store settings row, creating defaults if absent."""
    row = db.scalar(select(StoreSettings).order_by(StoreSettings.id).limit(1))
    if row is None:
        row = StoreSettings(id=1)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


@router.get("", response_model=StoreSettingsOut)
def read_store_settings(db: Session = Depends(get_db)):
    return get_or_create_store_settings(db)


@router.patch("", response_model=StoreSettingsOut)
def update_store_settings(
    payload: StoreSettingsUpdate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = get_or_create_store_settings(db)
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        if isinstance(value, str):
            value = value.strip()
            if field in ("store_name", "address", "phone", "dl_numbers", "pharmacist_name", "pharmacist_qualification", "invoice_prefix") and not value:
                raise HTTPException(422, f"{field.replace('_', ' ')} cannot be blank")
            if field == "gstin" and not value:
                value = None
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return row
