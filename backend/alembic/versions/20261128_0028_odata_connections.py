"""подключение организации к базе 1С по OData

Revision ID: 0028
Revises: 0027
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "odata_connections",
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column("username", sa.String(200), nullable=False),
        sa.Column("password_encrypted", sa.Text(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("check_ok", sa.Boolean()),
        sa.Column("check_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("kinds", postgresql.JSONB()),
        sa.Column("updated_by", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_odata_connections_company_id_companies",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name="fk_odata_connections_updated_by_users"
        ),
        sa.PrimaryKeyConstraint("company_id", name="pk_odata_connections"),
    )


def downgrade() -> None:
    op.drop_table("odata_connections")
