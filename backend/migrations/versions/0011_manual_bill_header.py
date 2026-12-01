from alembic import op
import sqlalchemy as sa


revision = "0011_manual_bill_header"
down_revision = "0010_shop_operations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("bills", sa.Column("seller_name", sa.String(length=180), nullable=True))
    op.add_column("bills", sa.Column("seller_address", sa.String(length=255), nullable=True))
    op.add_column("bills", sa.Column("seller_phone", sa.String(length=80), nullable=True))
    op.add_column("bills", sa.Column("seller_dl_numbers", sa.String(length=160), nullable=True))
    op.add_column("bills", sa.Column("pharmacist_name", sa.String(length=120), nullable=True))
    op.add_column("bills", sa.Column("pharmacist_qualification", sa.String(length=80), nullable=True))


def downgrade():
    op.drop_column("bills", "pharmacist_qualification")
    op.drop_column("bills", "pharmacist_name")
    op.drop_column("bills", "seller_dl_numbers")
    op.drop_column("bills", "seller_phone")
    op.drop_column("bills", "seller_address")
    op.drop_column("bills", "seller_name")
