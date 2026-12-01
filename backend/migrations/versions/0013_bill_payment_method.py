from alembic import op
import sqlalchemy as sa


revision = "0013_bill_payment_method"
down_revision = "0012_admin_sms_reset"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "bills",
        sa.Column("payment_method", sa.String(length=20), server_default="cash", nullable=False),
    )


def downgrade():
    op.drop_column("bills", "payment_method")
