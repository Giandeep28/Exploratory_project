from alembic import op
import sqlalchemy as sa

revision = "0009_production_checks"
down_revision = "0008_inventory_source"
branch_labels = None
depends_on = None


def upgrade():
    op.create_check_constraint("ck_inventory_quantity", "inventory", "quantity >= 0")
    op.create_check_constraint("ck_inventory_tax", "inventory", "sgst_percent >= 0 AND cgst_percent >= 0")
    op.create_check_constraint("ck_bill_item_discount", "bill_items", "dis_percent >= 0 AND dis_percent <= 100")


def downgrade():
    op.drop_constraint("ck_bill_item_discount", "bill_items", type_="check")
    op.drop_constraint("ck_inventory_tax", "inventory", type_="check")
    op.drop_constraint("ck_inventory_quantity", "inventory", type_="check")
