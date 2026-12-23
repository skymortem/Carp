"""Признак запуска и время подтверждения работы двигателя на автозапуске."""
import sqlalchemy as sa
from alembic import op

revision = "0007_autostart"
down_revision = "0006_activity"
branch_labels = None
depends_on = None


def upgrade():
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("engine_sessions")}
    if "start_event" not in columns:
        op.add_column("engine_sessions", sa.Column("start_event", sa.Integer()))
    if "autostart_at" not in columns:
        op.add_column("engine_sessions", sa.Column("autostart_at", sa.DateTime(timezone=True)))


def downgrade():
    with op.batch_alter_table("engine_sessions") as batch:
        batch.drop_column("autostart_at")
        batch.drop_column("start_event")
