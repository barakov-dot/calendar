"""напоминания в выходные — по желанию каждого

Revision ID: 0026
Revises: 0025
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notification_settings", sa.Column("weekends", sa.Boolean()))


def downgrade() -> None:
    op.drop_column("notification_settings", "weekends")
