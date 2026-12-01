from alembic import op
import sqlalchemy as sa

revision = "0005_normalize_invoice_items"
down_revision = "0004_unique_products"
branch_labels = None
depends_on = None


def upgrade():
    # Product identity lives once in extracted_products; invoice rows refer to it by product_id.
    op.alter_column("source_document_items", "product_id", existing_type=sa.Integer(), nullable=False)
    op.create_unique_constraint("uq_source_item_line", "source_document_items", ["document_id", "line_number"])
    op.drop_column("source_document_items", "item_name")


def downgrade():
    op.add_column("source_document_items", sa.Column("item_name", sa.String(255), nullable=True))
    op.execute(sa.text(
        "UPDATE source_document_items i JOIN extracted_products p ON p.id=i.product_id "
        "SET i.item_name=p.canonical_name"
    ))
    op.alter_column("source_document_items", "item_name", existing_type=sa.String(255), nullable=False)
    op.drop_constraint("uq_source_item_line", "source_document_items", type_="unique")
    op.alter_column("source_document_items", "product_id", existing_type=sa.Integer(), nullable=True)
