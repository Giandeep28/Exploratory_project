from alembic import op
import sqlalchemy as sa

revision = "0003_source_docs"
down_revision = "0002_users"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "source_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("document_type", sa.String(30), nullable=False, server_default="supplier_invoice"),
        sa.Column("supplier_name", sa.String(180), nullable=False),
        sa.Column("document_number", sa.String(80), nullable=False),
        sa.Column("document_date", sa.Date(), nullable=True),
        sa.Column("source_filename", sa.String(255), nullable=True),
        sa.UniqueConstraint("document_number", name="uq_source_documents_number"),
    )
    op.create_index("ix_source_documents_document_number", "source_documents", ["document_number"], unique=True)
    op.create_index("ix_source_documents_document_date", "source_documents", ["document_date"])
    op.create_table(
        "source_document_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("item_name", sa.String(255), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("pack_description", sa.String(100), nullable=True),
        sa.Column("batch_no", sa.String(80), nullable=True),
        sa.Column("expiry_text", sa.String(30), nullable=True),
        sa.Column("mrp", sa.Numeric(10, 2), nullable=True),
        sa.Column("unit_rate", sa.Numeric(10, 2), nullable=True),
        sa.Column("line_total", sa.Numeric(12, 2), nullable=True),
        sa.Column("transcription_note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["document_id"], ["source_documents.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_source_document_items_document_id", "source_document_items", ["document_id"])


def downgrade():
    op.drop_index("ix_source_document_items_document_id", table_name="source_document_items")
    op.drop_table("source_document_items")
    op.drop_index("ix_source_documents_document_date", table_name="source_documents")
    op.drop_index("ix_source_documents_document_number", table_name="source_documents")
    op.drop_table("source_documents")
