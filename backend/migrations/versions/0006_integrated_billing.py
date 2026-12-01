from alembic import op
import sqlalchemy as sa

revision = "0006_integrated_billing"
down_revision = "0005_normalize_invoice_items"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("batches", sa.Column("hsn", sa.String(20), nullable=True))
    op.add_column("batches", sa.Column("o_mrp", sa.Numeric(10, 2), nullable=True))
    op.add_column("batches", sa.Column("mrp", sa.Numeric(10, 2), nullable=True))
    op.add_column("batches", sa.Column("rate", sa.Numeric(10, 2), nullable=True))
    op.add_column("batches", sa.Column("sgst_percent", sa.Numeric(5, 2), nullable=False, server_default="0"))
    op.add_column("batches", sa.Column("cgst_percent", sa.Numeric(5, 2), nullable=False, server_default="0"))

    op.create_table(
        "bills",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_no", sa.String(40), nullable=False),
        sa.Column("bill_date", sa.Date(), nullable=False),
        sa.Column("cases", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("subtotal", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("total_discount", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("sgst_payable", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("cgst_payable", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("cr_dr_note", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("grand_total", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_bills_invoice_no", "bills", ["invoice_no"], unique=True)

    op.create_table(
        "bill_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bill_id", sa.Integer(), nullable=False),
        sa.Column("sno", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("product_name", sa.String(180), nullable=False),
        sa.Column("o_mrp", sa.Numeric(10, 2), nullable=False),
        sa.Column("hsn", sa.String(20), nullable=False),
        sa.Column("batch_no", sa.String(80), nullable=False),
        sa.Column("exp_date", sa.String(10), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("free_qty", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mrp", sa.Numeric(10, 2), nullable=False),
        sa.Column("rate", sa.Numeric(10, 2), nullable=False),
        sa.Column("dis_percent", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("sgst_percent", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("cgst_percent", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("bill_id", "sno", name="uq_bill_line_number"),
        sa.CheckConstraint("qty > 0 AND free_qty >= 0", name="ck_bill_item_quantities"),
    )
    op.create_index("ix_bill_items_bill_id", "bill_items", ["bill_id"])
    op.create_index("ix_bill_items_batch_id", "bill_items", ["batch_id"])

    op.create_table(
        "stock_notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("product_name", sa.String(180), nullable=False),
        sa.Column("batch_no", sa.String(80), nullable=False),
        sa.Column("remaining_qty", sa.Integer(), nullable=False),
        sa.Column("threshold_qty", sa.Integer(), nullable=False),
        sa.Column("message", sa.String(255), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_stock_notifications_batch_id", "stock_notifications", ["batch_id"])


def downgrade():
    op.drop_index("ix_stock_notifications_batch_id", table_name="stock_notifications")
    op.drop_table("stock_notifications")
    op.drop_index("ix_bill_items_batch_id", table_name="bill_items")
    op.drop_index("ix_bill_items_bill_id", table_name="bill_items")
    op.drop_table("bill_items")
    op.drop_index("ix_bills_invoice_no", table_name="bills")
    op.drop_table("bills")
    for col in ("cgst_percent", "sgst_percent", "rate", "mrp", "o_mrp", "hsn"):
        op.drop_column("batches", col)
