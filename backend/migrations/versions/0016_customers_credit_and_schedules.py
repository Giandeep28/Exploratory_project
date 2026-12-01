from alembic import op
import sqlalchemy as sa


revision = "0016_customers_and_schedules"
down_revision = "0015_store_settings_and_billing"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("medicines", sa.Column("schedule_type", sa.String(length=10), nullable=False, server_default="OTC"))

    op.create_table(
        "customers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("address", sa.String(length=255), nullable=True),
        sa.Column("gstin", sa.String(length=20), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_customers_name", "customers", ["name"])
    op.create_index("ix_customers_phone", "customers", ["phone"])

    op.create_table(
        "customer_payments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bill_id", sa.Integer(), sa.ForeignKey("bills.id", ondelete="SET NULL"), nullable=True),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("payment_method", sa.String(length=20), nullable=False, server_default="cash"),
        sa.Column("reference", sa.String(length=80), nullable=True),
        sa.Column("received_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_customer_payments_customer_id", "customer_payments", ["customer_id"])
    op.create_index("ix_customer_payments_bill_id", "customer_payments", ["bill_id"])

    op.add_column("bills", sa.Column("customer_id", sa.Integer(), nullable=True))
    op.add_column("bills", sa.Column("customer_name_snapshot", sa.String(length=180), nullable=True))
    op.add_column("bills", sa.Column("doctor_name", sa.String(length=180), nullable=True))
    op.add_column("bills", sa.Column("amount_paid", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column("bills", sa.Column("balance_due", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.create_index("ix_bills_customer_id", "bills", ["customer_id"])
    op.create_foreign_key("fk_bills_customer", "bills", "customers", ["customer_id"], ["id"], ondelete="SET NULL")


def downgrade():
    op.drop_constraint("fk_bills_customer", "bills", type_="foreignkey")
    op.drop_index("ix_bills_customer_id", table_name="bills")
    op.drop_column("bills", "balance_due")
    op.drop_column("bills", "amount_paid")
    op.drop_column("bills", "doctor_name")
    op.drop_column("bills", "customer_name_snapshot")
    op.drop_column("bills", "customer_id")
    op.drop_table("customer_payments")
    op.drop_table("customers")
    op.drop_column("medicines", "schedule_type")
