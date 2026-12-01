from alembic import op
import sqlalchemy as sa

revision = "0007_production_fields"
down_revision = "0006_integrated_billing"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("medicines", sa.Column("brand_name", sa.String(150), nullable=True))
    op.add_column("medicines", sa.Column("generic_salt", sa.String(255), nullable=True))
    op.add_column("medicines", sa.Column("power_or_volume", sa.String(50), nullable=True))
    op.add_column("medicines", sa.Column("category", sa.String(100), nullable=True))
    op.add_column("medicines", sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.add_column("medicines", sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()))
    op.add_column("batches", sa.Column("shelf_section", sa.String(100), nullable=True))


def downgrade():
    op.drop_column("batches", "shelf_section")
    for column in ("updated_at", "created_at", "category", "power_or_volume", "generic_salt", "brand_name"):
        op.drop_column("medicines", column)
