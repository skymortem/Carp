"""Последняя активность устройства StarLine независимо от времени замера OBD."""
import sqlalchemy as sa
from alembic import op

revision = "0006_activity"
down_revision = "0005_history"
branch_labels = None
depends_on = None


def upgrade():
    # Из старых снимков нельзя восстановить activity_ts.
    if "last_activity_at" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("cars")}:
        op.add_column("cars", sa.Column("last_activity_at", sa.DateTime(timezone=True)))


def downgrade():
    with op.batch_alter_table("cars") as batch:
        batch.drop_column("last_activity_at")
