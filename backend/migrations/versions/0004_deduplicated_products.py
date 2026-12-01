from alembic import op
import sqlalchemy as sa

revision = "0004_unique_products"
down_revision = "0003_source_docs"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "extracted_products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("canonical_name", sa.String(255), nullable=False),
        sa.Column("normalized_name", sa.String(255), nullable=False),
        sa.Column("category", sa.String(40), nullable=False, server_default="unclassified"),
        sa.UniqueConstraint("normalized_name", name="uq_extracted_products_normalized_name"),
    )
    op.create_index("ix_extracted_products_canonical_name", "extracted_products", ["canonical_name"], unique=True)
    op.add_column("source_document_items", sa.Column("product_id", sa.Integer(), nullable=True))
    op.create_index("ix_source_document_items_product_id", "source_document_items", ["product_id"])
    op.create_foreign_key(
        "fk_source_document_items_product_id_extracted_products",
        "source_document_items", "extracted_products", ["product_id"], ["id"],
    )
    op.create_table(
        "shelf_photo_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("source_filename", sa.String(255), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("observation_note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["product_id"], ["extracted_products.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("product_id", "source_filename", name="uq_shelf_product_photo"),
    )
    op.create_index("ix_shelf_photo_observations_product_id", "shelf_photo_observations", ["product_id"])


def downgrade():
    op.drop_index("ix_shelf_photo_observations_product_id", table_name="shelf_photo_observations")
    op.drop_table("shelf_photo_observations")
    op.drop_constraint("fk_source_document_items_product_id_extracted_products", "source_document_items", type_="foreignkey")
    op.drop_index("ix_source_document_items_product_id", table_name="source_document_items")
    op.drop_column("source_document_items", "product_id")
    op.drop_table("extracted_products")
