from datetime import date, datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

ScheduleType = Literal["OTC", "H", "H1", "X"]


class MedicineIn(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    brand_name: str | None = Field(default=None, max_length=150)
    generic_salt: str | None = Field(default=None, max_length=255)
    power_or_volume: str | None = Field(default=None, max_length=50)
    category: str | None = Field(default=None, max_length=100)
    schedule_type: ScheduleType = "OTC"
    barcode: str | None = Field(default=None, max_length=80)
    company: str | None = None
    price: float = Field(ge=0)
    threshold_qty: int = Field(default=10, ge=0)


class MedicineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=180)
    brand_name: str | None = Field(default=None, max_length=150)
    generic_salt: str | None = Field(default=None, max_length=255)
    power_or_volume: str | None = Field(default=None, max_length=50)
    category: str | None = Field(default=None, max_length=100)
    schedule_type: ScheduleType | None = None
    barcode: str | None = Field(default=None, max_length=80)
    company: str | None = Field(default=None, max_length=180)
    price: float | None = Field(default=None, ge=0)
    threshold_qty: int | None = Field(default=None, ge=0)


class MedicineOut(MedicineIn):
    id: int
    model_config = ConfigDict(from_attributes=True)


class BatchIn(BaseModel):
    medicine_id: int
    batch_no: str
    manufacturing_date: date | None = None
    expiry_date: date
    quantity: int = Field(gt=0)
    supplier_id: int | None = None
    hsn: str | None = Field(default=None, max_length=20)
    o_mrp: float | None = Field(default=None, ge=0)
    mrp: float | None = Field(default=None, ge=0)
    purchase_rate: float | None = Field(default=None, ge=0)
    rate: float | None = Field(default=None, ge=0)
    sgst_percent: float = Field(default=0, ge=0, le=100)
    cgst_percent: float = Field(default=0, ge=0, le=100)
    shelf_section: str | None = Field(default=None, max_length=100)


class BatchOut(BatchIn):
    id: int
    quantity: int = Field(ge=0)
    model_config = ConfigDict(from_attributes=True)


class BatchUpdate(BaseModel):
    supplier_id: int | None = None
    batch_no: str | None = Field(default=None, min_length=1, max_length=80)
    manufacturing_date: date | None = None
    expiry_date: date | None = None
    hsn: str | None = Field(default=None, max_length=20)
    o_mrp: float | None = Field(default=None, ge=0)
    mrp: float | None = Field(default=None, ge=0)
    purchase_rate: float | None = Field(default=None, ge=0)
    rate: float | None = Field(default=None, ge=0)
    sgst_percent: float | None = Field(default=None, ge=0, le=100)
    cgst_percent: float | None = Field(default=None, ge=0, le=100)
    shelf_section: str | None = Field(default=None, max_length=100)


class StockAdjustmentIn(BaseModel):
    quantity_delta: int
    reason: str = Field(min_length=3, max_length=255)

    @model_validator(mode="after")
    def require_nonzero_change(self):
        if self.quantity_delta == 0:
            raise ValueError("Quantity change must not be zero")
        return self

