"""Preserve unfinished Telegram signup across restarts."""

import sqlalchemy as sa
from alembic import op

revision = "a6fb17c050ec"
down_revision = "d7e3b9a51c20"


def upgrade() -> None:
    op.add_column("user", sa.Column("signup_step", sa.String(12), nullable=False, server_default="done"))


def downgrade() -> None:
    op.drop_column("user", "signup_step")
