from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


PaymentMethod = Literal["cash", "upi", "card", "credit"]
TaxMode = Literal["exclusive", "inclusive"]


class AllocateRequest(BaseModel):
    medicine_id: int
    qty: int = Field(gt=0)


class AllocatedBatchOut(BaseModel):
    batch_id: int
    medicine_id: int
    product_name: str
    hsn: str
    batch_no: str
    exp_date: str
    o_mrp: Decimal
    mrp: Decimal
    rate: Decimal
    sgst_percent: Decimal
    cgst_percent: Decimal
    available_qty: int
    allocated_qty: int


class InventoryOptionOut(BaseModel):
    id: int
    medicine_id: int
    product_name: str
    brand_name: str
    schedule_type: str = "OTC"
    barcode: str | None = None
    hsn: str
    batch_no: str
    exp_date: str
    o_mrp: Decimal
    mrp: Decimal
    rate: Decimal
    sgst_percent: Decimal
    cgst_percent: Decimal
    quantity: int
    low_stock_threshold: int


class BillItemCreate(BaseModel):
    batch_id: int
    qty: int = Field(gt=0)
    free_qty: int = Field(default=0, ge=0)
    rate: Decimal | None = Field(default=None, ge=0)
    dis_percent: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    sgst_percent: Decimal | None = Field(default=None, ge=0, le=100)
    cgst_percent: Decimal | None = Field(default=None, ge=0, le=100)
    igst_percent: Decimal | None = Field(default=None, ge=0, le=100)


class BillCreate(BaseModel):
    invoice_no: str = Field(min_length=1, max_length=40)
    seller_name: str = Field(min_length=1, max_length=180)
    seller_address: str = Field(min_length=1, max_length=255)
    seller_phone: str = Field(min_length=1, max_length=80)
    seller_gstin: str | None = Field(default=None, max_length=20)
    seller_dl_numbers: str = Field(min_length=1, max_length=160)
    pharmacist_name: str = Field(min_length=1, max_length=120)
    pharmacist_qualification: str = Field(min_length=1, max_length=80)
    customer_id: int | None = None
    customer_name: str | None = Field(default=None, max_length=180)
    customer_phone: str | None = Field(default=None, max_length=40)
    customer_address: str | None = Field(default=None, max_length=255)
    doctor_name: str | None = Field(default=None, max_length=180)
    buyer_gstin: str | None = Field(default=None, max_length=20)
    bill_date: date | None = None
    cases: int = Field(default=0, ge=0)
    tax_mode: TaxMode = "exclusive"
    is_igst: bool = False
    cr_dr_note: Decimal = Decimal("0.00")
    round_off: Decimal = Field(default=Decimal("0.00"), ge=-10, le=10)
    payment_method: PaymentMethod = "cash"
    amount_paid: Decimal | None = Field(default=None, ge=0)
    draft_bill_id: int | None = None
    items: list[BillItemCreate] = Field(min_length=1)

    @field_validator(
        "invoice_no", "seller_name", "seller_address", "seller_phone",
        "seller_dl_numbers", "pharmacist_name", "pharmacist_qualification",
    )
    @classmethod
    def required_invoice_text_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This invoice field is required.")
        return value


class BillItemOut(BaseModel):
    id: int
    sno: int
    batch_id: int
    product_name: str
    o_mrp: Decimal
    hsn: str
    batch_no: str
    exp_date: str
    qty: int
    free_qty: int
    returned_qty: int = 0
    mrp: Decimal
    rate: Decimal
    dis_percent: Decimal
    sgst_percent: Decimal
    cgst_percent: Decimal
    igst_percent: Decimal = Decimal("0.00")
    amount: Decimal
    model_config = ConfigDict(from_attributes=True)


class BillReturnItemIn(BaseModel):
    bill_item_id: int
    qty: int = Field(gt=0)


class BillReturnCreate(BaseModel):
    reason: str = Field(min_length=3, max_length=255)
    items: list[BillReturnItemIn] = Field(min_length=1)


class BillReturnItemOut(BaseModel):
    id: int
    bill_item_id: int
    batch_id: int
    qty: int
    refund_amount: Decimal
    model_config = ConfigDict(from_attributes=True)


class BillReturnOut(BaseModel):
    id: int
    reason: str
    refund_amount: Decimal
    created_at: datetime
    items: list[BillReturnItemOut]
    model_config = ConfigDict(from_attributes=True)


class StockAlertOut(BaseModel):
    id: int
    batch_id: int
    product_name: str
    batch_no: str
    remaining_qty: int
    threshold_qty: int
    message: str
    is_read: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class GstSlabSummary(BaseModel):
    slab_label: str
    taxable_total: Decimal
    scheme: Decimal = Decimal("0.00")
    discount: Decimal
    sgst: Decimal
    cgst: Decimal
    igst: Decimal = Decimal("0.00")
    total_gst: Decimal


class BillResponse(BaseModel):
    id: int
    invoice_no: str
    seller_name: str | None = None
    seller_address: str | None = None
    seller_phone: str | None = None
    seller_gstin: str | None = None
    seller_dl_numbers: str | None = None
    pharmacist_name: str | None = None
    pharmacist_qualification: str | None = None
    customer_id: int | None = None
    customer_name_snapshot: str | None = None
    doctor_name: str | None = None
    buyer_gstin: str | None = None
    bill_date: date
    cases: int
    tax_mode: str = "exclusive"
    is_igst: bool = False
    subtotal: Decimal
    total_discount: Decimal
    sgst_payable: Decimal
    cgst_payable: Decimal
    igst_payable: Decimal = Decimal("0.00")
    cr_dr_note: Decimal
    round_off: Decimal = Decimal("0.00")
    grand_total: Decimal
    amount_paid: Decimal = Decimal("0.00")
    balance_due: Decimal = Decimal("0.00")
    payment_method: str = "cash"
    status: str
    void_reason: str | None = None
    voided_at: datetime | None = None
    items: list[BillItemOut]
    returns: list[BillReturnOut] = []
    gst_summary: list[GstSlabSummary]
    low_stock_alerts: list[StockAlertOut]


class BillHistoryOut(BaseModel):
    id: int
    invoice_no: str
    bill_date: date
    customer_name_snapshot: str | None = None
    grand_total: Decimal
    balance_due: Decimal = Decimal("0.00")
    payment_method: str = "cash"
    status: str
    model_config = ConfigDict(from_attributes=True)
