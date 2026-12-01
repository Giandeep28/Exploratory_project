from alembic import op
import sqlalchemy as sa


revision = "0015_store_settings_and_billing"
down_revision = "0014_bill_returns"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "store_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("store_name", sa.String(length=180), nullable=False, server_default="SHREE SHYAM MEDICAL STORE"),
        sa.Column("address", sa.String(length=255), nullable=False, server_default="Bidhauli, Dehradun, Uttarakhand, D.dun"),
        sa.Column("phone", sa.String(length=80), nullable=False, server_default="8077646448, 6397119797"),
        sa.Column("gstin", sa.String(length=20), nullable=True),
        sa.Column("dl_numbers", sa.String(length=160), nullable=False, server_default="UA-DEH-142081 & UA-DEH-142082"),
        sa.Column("pharmacist_name", sa.String(length=120), nullable=False, server_default="Drx. LAKKI"),
        sa.Column("pharmacist_qualification", sa.String(length=80), nullable=False, server_default="B. PHARMA"),
        sa.Column("default_tax_mode", sa.String(length=20), nullable=False, server_default="exclusive"),
        sa.Column(
            "default_terms",
            sa.Text(),
            nullable=True,
        ),
        sa.Column("invoice_prefix", sa.String(length=20), nullable=False, server_default="SSM"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.execute(
        sa.text(
            "INSERT INTO store_settings (id, store_name, address, phone, dl_numbers, pharmacist_name, pharmacist_qualification, default_tax_mode, default_terms, invoice_prefix) "
            "VALUES (1, 'SHREE SHYAM MEDICAL STORE', 'Bidhauli, Dehradun, Uttarakhand, D.dun', '8077646448, 6397119797', "
            "'UA-DEH-142081 & UA-DEH-142082', 'Drx. LAKKI', 'B. PHARMA', 'exclusive', "
            "'Goods once sold will not be taken back or exchanged.\\nAll disputes subject to Dehradun Jurisdiction only.', 'SSM')"
        )
    )

    op.add_column("inventory", sa.Column("purchase_rate", sa.Numeric(10, 2), nullable=True))

    op.add_column("bills", sa.Column("seller_gstin", sa.String(length=20), nullable=True))
    op.add_column("bills", sa.Column("buyer_gstin", sa.String(length=20), nullable=True))
    op.add_column("bills", sa.Column("tax_mode", sa.String(length=20), nullable=False, server_default="exclusive"))
    op.add_column("bills", sa.Column("is_igst", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("bills", sa.Column("igst_payable", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column("bills", sa.Column("round_off", sa.Numeric(6, 2), nullable=False, server_default="0"))
    op.add_column("bills", sa.Column("created_by_user_id", sa.Integer(), nullable=True))
    op.add_column("bills", sa.Column("voided_by_user_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_bills_created_by_user", "bills", "users", ["created_by_user_id"], ["id"], ondelete="SET NULL")
    op.create_foreign_key("fk_bills_voided_by_user", "bills", "users", ["voided_by_user_id"], ["id"], ondelete="SET NULL")

    op.add_column("bill_items", sa.Column("igst_percent", sa.Numeric(5, 2), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("bill_items", "igst_percent")
    op.drop_constraint("fk_bills_voided_by_user", "bills", type_="foreignkey")
    op.drop_constraint("fk_bills_created_by_user", "bills", type_="foreignkey")
    op.drop_column("bills", "voided_by_user_id")
    op.drop_column("bills", "created_by_user_id")
    op.drop_column("bills", "round_off")
    op.drop_column("bills", "igst_payable")
    op.drop_column("bills", "is_igst")
    op.drop_column("bills", "tax_mode")
    op.drop_column("bills", "buyer_gstin")
    op.drop_column("bills", "seller_gstin")
    op.drop_column("inventory", "purchase_rate")
    op.drop_table("store_settings")
