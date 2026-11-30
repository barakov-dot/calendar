"""перенос выплаты зарплаты и аванса на следующий рабочий день

Revision ID: 0027
Revises: 0026
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("postponed_from", sa.Date()))


def downgrade() -> None:
    op.drop_column("tasks", "postponed_from")
