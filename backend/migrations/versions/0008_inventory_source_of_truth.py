from alembic import op
import sqlalchemy as sa

revision = "0008_inventory_source"
down_revision = "0007_production_fields"
branch_labels = None
depends_on = None


def upgrade():
    # Billing history is now the single source for sales, so retire the duplicate sales tables.
    op.drop_table("sale_items")
    op.drop_table("sales")
    # The production-facing table name is inventory; each row is one medicine batch.
    op.rename_table("batches", "inventory")


def downgrade():
    op.rename_table("inventory", "batches")
    op.create_table(
        "sales",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_no", sa.String(40), nullable=False),
        sa.Column("sold_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.UniqueConstraint("invoice_no"),
    )
    op.create_table(
        "sale_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("medicine_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(10, 2), nullable=False),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["medicine_id"], ["medicines.id"]),
    )
