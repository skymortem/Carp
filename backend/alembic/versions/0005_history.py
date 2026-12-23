"""Источники моточасов, проверки диагностики и сообщения о заправках."""
import sqlalchemy as sa
from alembic import op

revision = "0005_history"
down_revision = "0004_engine_fuel"
branch_labels = None
depends_on = None

COLUMNS = {
    "star_snaps": {
        "motohours_native": sa.Integer(),
        "motohours_calculated": sa.Integer(),
        "motohours_source": sa.String(),
    },
    "device_settings": {
        name: sa.DateTime(timezone=True)
        for name in ("obd_checked_at", "obd_success_at", "start_checked_at", "start_success_at")
    },
    "fuel_fills": {"telegram_question": sa.String(), "telegram_answer": sa.String()},
}


def upgrade():
    # До Alembic часть баз создавалась через metadata.create_all().
    inspector = sa.inspect(op.get_bind())
    for table, columns in COLUMNS.items():
        existing = {c["name"] for c in inspector.get_columns(table)}
        for name, kind in columns.items():
            if name not in existing:
                op.add_column(table, sa.Column(name, kind, nullable=True))
    op.execute("UPDATE star_snaps SET motohours_source = 'unknown' "
               "WHERE motohours_minutes IS NOT NULL AND motohours_source IS NULL")
    # Исправляем уже сдвинутые назад планы. Планы без журнала оставляем как есть.
    op.execute("""
        UPDATE service_plans SET (last_date, last_mileage_km, last_motohours) = (
            SELECT done_at, mileage_km, motohours FROM service_logs
            WHERE plan_id = service_plans.id AND car_id = service_plans.car_id
            ORDER BY done_at DESC, id DESC LIMIT 1
        ) WHERE EXISTS (
            SELECT 1 FROM service_logs WHERE plan_id = service_plans.id
            AND car_id = service_plans.car_id AND done_at IS NOT NULL
            AND (service_plans.last_date IS NULL OR done_at >= service_plans.last_date)
        )
    """)


def downgrade():
    for table, columns in COLUMNS.items():
        with op.batch_alter_table(table) as batch:
            for name in columns:
                batch.drop_column(name)
