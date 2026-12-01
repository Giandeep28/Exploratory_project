from alembic import op
import sqlalchemy as sa

revision = "0010_shop_operations"
down_revision = "0009_production_checks"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("bills", sa.Column("status", sa.String(length=20), server_default="completed", nullable=False))
    op.add_column("bills", sa.Column("void_reason", sa.String(length=255), nullable=True))
    op.add_column("bills", sa.Column("voided_at", sa.DateTime(), nullable=True))

    op.create_table(
        "stock_movements",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("inventory.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("movement_type", sa.String(length=30), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("reference", sa.String(length=80), nullable=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_stock_movements_batch_id", "stock_movements", ["batch_id"])
    op.create_index("ix_stock_movements_created_at", "stock_movements", ["created_at"])

    op.create_table(
        "sns_dispatches",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("event_key", sa.String(length=140), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("sent_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("event_key", name="uq_sns_dispatch_event_key"),
    )


def downgrade():
    op.drop_table("sns_dispatches")
    op.drop_index("ix_stock_movements_created_at", table_name="stock_movements")
    op.drop_index("ix_stock_movements_batch_id", table_name="stock_movements")
    op.drop_table("stock_movements")
    op.drop_column("bills", "voided_at")
    op.drop_column("bills", "void_reason")
    op.drop_column("bills", "status")
