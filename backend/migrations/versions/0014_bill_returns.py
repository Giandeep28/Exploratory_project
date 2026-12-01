from alembic import op
import sqlalchemy as sa


revision = "0014_bill_returns"
down_revision = "0013_bill_payment_method"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "bill_returns",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("bill_id", sa.Integer(), sa.ForeignKey("bills.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("refund_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_bill_returns_bill_id", "bill_returns", ["bill_id"])

    op.create_table(
        "bill_return_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("return_id", sa.Integer(), sa.ForeignKey("bill_returns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bill_item_id", sa.Integer(), sa.ForeignKey("bill_items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("inventory.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("refund_amount", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint("qty > 0", name="ck_bill_return_item_qty"),
    )
    op.create_index("ix_bill_return_items_return_id", "bill_return_items", ["return_id"])
    op.create_index("ix_bill_return_items_bill_item_id", "bill_return_items", ["bill_item_id"])
    op.create_index("ix_bill_return_items_batch_id", "bill_return_items", ["batch_id"])


def downgrade():
    op.drop_index("ix_bill_return_items_batch_id", table_name="bill_return_items")
    op.drop_index("ix_bill_return_items_bill_item_id", table_name="bill_return_items")
    op.drop_index("ix_bill_return_items_return_id", table_name="bill_return_items")
    op.drop_table("bill_return_items")
    op.drop_index("ix_bill_returns_bill_id", table_name="bill_returns")
    op.drop_table("bill_returns")
