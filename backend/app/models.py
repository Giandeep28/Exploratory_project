from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Medicine(Base):
    __tablename__ = "medicines"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(180), unique=True, index=True)
    brand_name: Mapped[str | None] = mapped_column(String(150))
    generic_salt: Mapped[str | None] = mapped_column(String(255))
    power_or_volume: Mapped[str | None] = mapped_column(String(50))
    category: Mapped[str | None] = mapped_column(String(100))
    schedule_type: Mapped[str] = mapped_column(String(10), default="OTC", server_default="OTC")
    barcode: Mapped[str | None] = mapped_column(String(80), unique=True, index=True)
    company: Mapped[str | None] = mapped_column(String(180))
    price: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    threshold_qty: Mapped[int] = mapped_column(Integer, default=10)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    batches: Mapped[list["Batch"]] = relationship(back_populates="medicine", cascade="all, delete-orphan")


class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(180), unique=True)
    phone: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str | None] = mapped_column(String(180))
    gstin: Mapped[str | None] = mapped_column(String(20))
    dl_number: Mapped[str | None] = mapped_column(String(80))
    address: Mapped[str | None] = mapped_column(String(255))
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_number: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), index=True)
    order_date: Mapped[date] = mapped_column(Date)
    expected_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="ordered", server_default="ordered")
    notes: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    items: Mapped[list["PurchaseOrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="CASCADE"), index=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id", ondelete="RESTRICT"), index=True)
    ordered_qty: Mapped[int] = mapped_column(Integer)
    received_qty: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    expected_purchase_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    order: Mapped[PurchaseOrder] = relationship(back_populates="items")


class PurchaseInvoice(Base):
    __tablename__ = "purchase_invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), index=True)
    po_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_orders.id", ondelete="SET NULL"))
    invoice_number: Mapped[str] = mapped_column(String(80), index=True)
    invoice_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    total_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    paid_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    balance_due: Mapped[float] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SupplierPayment(Base):
    __tablename__ = "supplier_payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="CASCADE"), index=True)
    purchase_invoice_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_invoices.id", ondelete="SET NULL"))
    amount: Mapped[float] = mapped_column(Numeric(12, 2))
    payment_method: Mapped[str] = mapped_column(String(20), default="bank", server_default="bank")
    reference: Mapped[str | None] = mapped_column(String(80))
    paid_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(180))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="user")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    auth_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PasswordResetChallenge(Base):
    __tablename__ = "password_reset_challenges"
    __table_args__ = (UniqueConstraint("user_id", name="uq_password_reset_user"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime)
    send_window_started_at: Mapped[datetime] = mapped_column(DateTime)
    send_count: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)


class Batch(Base):
    __tablename__ = "inventory"
    __table_args__ = (UniqueConstraint("medicine_id", "batch_no", name="uq_medicine_batch"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    batch_no: Mapped[str] = mapped_column(String(80))
    manufacturing_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date] = mapped_column(Date, index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    hsn: Mapped[str | None] = mapped_column(String(20))
    o_mrp: Mapped[float | None] = mapped_column(Numeric(10, 2))
    mrp: Mapped[float | None] = mapped_column(Numeric(10, 2))
    purchase_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    sgst_percent: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    cgst_percent: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    shelf_section: Mapped[str | None] = mapped_column(String(100))
    received_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    medicine: Mapped[Medicine] = relationship(back_populates="batches")


class StockMovement(Base):
    """Auditable record for stock received, sold, returned, or adjusted."""
    __tablename__ = "stock_movements"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("inventory.id", ondelete="RESTRICT"), index=True)
    movement_type: Mapped[str] = mapped_column(String(30))
    quantity_delta: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(255))
    reference: Mapped[str | None] = mapped_column(String(80))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class SourceDocument(Base):
    """Imported supplier documents; quantities are purchased quantities, not live stock."""
    __tablename__ = "source_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_type: Mapped[str] = mapped_column(String(30), default="supplier_invoice")
    supplier_name: Mapped[str] = mapped_column(String(180))
    document_number: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    document_date: Mapped[date | None] = mapped_column(Date, index=True)
    source_filename: Mapped[str | None] = mapped_column(String(255))
    items: Mapped[list["SourceDocumentItem"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class SourceDocumentItem(Base):
    __tablename__ = "source_document_items"
    __table_args__ = (UniqueConstraint("document_id", "line_number", name="uq_source_item_line"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("source_documents.id", ondelete="CASCADE"), index=True)
    line_number: Mapped[int] = mapped_column(Integer)
    product_id: Mapped[int] = mapped_column(ForeignKey("extracted_products.id"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    pack_description: Mapped[str | None] = mapped_column(String(100))
    batch_no: Mapped[str | None] = mapped_column(String(80))
    expiry_text: Mapped[str | None] = mapped_column(String(30))
    mrp: Mapped[float | None] = mapped_column(Numeric(10, 2))
    unit_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    line_total: Mapped[float | None] = mapped_column(Numeric(12, 2))
    transcription_note: Mapped[str | None] = mapped_column(Text)
    document: Mapped[SourceDocument] = relationship(back_populates="items")
    product: Mapped["ExtractedProduct | None"] = relationship(back_populates="invoice_lines")


class ExtractedProduct(Base):
    """One deduplicated product identity shared by invoice lines and photo sightings."""
    __tablename__ = "extracted_products"
    __table_args__ = (UniqueConstraint("normalized_name", name="uq_extracted_products_normalized_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    canonical_name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    normalized_name: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(40), default="unclassified")
    invoice_lines: Mapped[list[SourceDocumentItem]] = relationship(back_populates="product")
    photo_observations: Mapped[list["ShelfPhotoObservation"]] = relationship(back_populates="product", cascade="all, delete-orphan")


class StoreSettings(Base):
    """Persistent store profile, GST/license details, and billing defaults."""
    __tablename__ = "store_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    store_name: Mapped[str] = mapped_column(String(180), default="SHREE SHYAM MEDICAL STORE")
    address: Mapped[str] = mapped_column(String(255), default="Bidhauli, Dehradun, Uttarakhand, D.dun")
    phone: Mapped[str] = mapped_column(String(80), default="8077646448, 6397119797")
    gstin: Mapped[str | None] = mapped_column(String(20))
    dl_numbers: Mapped[str] = mapped_column(String(160), default="UA-DEH-142081 & UA-DEH-142082")
    pharmacist_name: Mapped[str] = mapped_column(String(120), default="Drx. LAKKI")
    pharmacist_qualification: Mapped[str] = mapped_column(String(80), default="B. PHARMA")
    default_tax_mode: Mapped[str] = mapped_column(String(20), default="exclusive", server_default="exclusive")
    default_terms: Mapped[str | None] = mapped_column(
        Text,
        default="Goods once sold will not be taken back or exchanged.\nAll disputes subject to Dehradun Jurisdiction only.",
    )
    invoice_prefix: Mapped[str] = mapped_column(String(20), default="SSM", server_default="SSM")
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class StoreReminder(Base):
    """Custom calendar reminders (license renewals, supplier payments, reorder follow-ups)."""
    __tablename__ = "store_reminders"
    id: Mapped[int] = mapped_column(primary_key=True)
    reminder_date: Mapped[date] = mapped_column(Date, index=True)
    title: Mapped[str] = mapped_column(String(180))
    category: Mapped[str] = mapped_column(String(30), default="other", server_default="other")
    notes: Mapped[str | None] = mapped_column(Text)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ShelfPhotoObservation(Base):
    __tablename__ = "shelf_photo_observations"
    __table_args__ = (UniqueConstraint("product_id", "source_filename", name="uq_shelf_product_photo"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("extracted_products.id", ondelete="CASCADE"), index=True)
    source_filename: Mapped[str] = mapped_column(String(255))
    quantity: Mapped[int | None] = mapped_column(Integer)
    observation_note: Mapped[str | None] = mapped_column(Text)
    product: Mapped[ExtractedProduct] = relationship(back_populates="photo_observations")


class ImportJob(Base):
    """Audit and deduplication log for automated and manual stock document imports."""
    __tablename__ = "import_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    file_sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(100))
    source_channel: Mapped[str] = mapped_column(String(20), default="browser", server_default="browser")
    extractor_used: Mapped[str] = mapped_column(String(30), default="digital", server_default="digital")
    status: Mapped[str] = mapped_column(String(20), default="completed", server_default="completed")
    medicines_created: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    batches_created: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    batches_updated: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    warnings_json: Mapped[str | None] = mapped_column(Text)
    result_json: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
