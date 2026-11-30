"""users.token_version: invalida access tokens no reset de senha e no logout (M3)

Só existe no banco do FastAPI (`fitai_fastapi`); o schema do Spring não muda.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # server_default preenche as linhas existentes com 0, então NOT NULL é seguro.
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer, nullable=False, server_default=sa.text("0")),
    )


def downgrade() -> None:
    op.drop_column("users", "token_version")
