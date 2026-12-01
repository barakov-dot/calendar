"""автоматическая загрузка налога АУСН из 1С

Revision ID: 0029
Revises: 0028
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "odata_connections",
        sa.Column("auto_ausn", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column("odata_connections", sa.Column("auto_checked_at", sa.DateTime(timezone=True)))
    op.add_column(
        "odata_connections",
        sa.Column("auto_message", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    for name in ("auto_message", "auto_checked_at", "auto_ausn"):
        op.drop_column("odata_connections", name)
