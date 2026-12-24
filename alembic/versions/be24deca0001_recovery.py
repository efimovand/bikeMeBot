"""Remember the provider job before polling."""
import sqlalchemy as sa
from alembic import op

revision = "be24deca0001"
down_revision = "a6fb17c050ec"
branch_labels = None
depends_on = None


def upgrade():
    if "kie_task_id" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("generation")}:
        op.add_column("generation", sa.Column("kie_task_id", sa.String(160), nullable=True))


def downgrade():
    op.drop_column("generation", "kie_task_id")
