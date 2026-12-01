from alembic import op
import sqlalchemy as sa


revision = "0019_import_jobs"
down_revision = "0018_reminders_and_rbac"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "import_jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=True),
        sa.Column("source_channel", sa.String(length=20), nullable=False, server_default="browser"),
        sa.Column("extractor_used", sa.String(length=30), nullable=False, server_default="digital"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="completed"),
        sa.Column("medicines_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("batches_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("batches_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("warnings_json", sa.Text(), nullable=True),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("uq_import_jobs_sha256", "import_jobs", ["file_sha256"], unique=True)
    op.create_index("ix_import_jobs_created_at", "import_jobs", ["created_at"])


def downgrade():
    op.drop_index("ix_import_jobs_created_at", table_name="import_jobs")
    op.drop_index("uq_import_jobs_sha256", table_name="import_jobs")
    op.drop_table("import_jobs")
