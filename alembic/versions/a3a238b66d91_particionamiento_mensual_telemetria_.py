"""particionamiento_mensual_telemetria_instantanea

Revision ID: a3a238b66d91
Revises: 98c93672f85b
Create Date: 2026-11-15 09:27:51.734478

Aplica particionamiento mensual nativo por RANGE (TO_DAYS(recorded_at))
sobre telemetry_instantaneous en MySQL InnoDB (Issue #240, Etapa 3).
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3a238b66d91"
down_revision: str | Sequence[str] | None = "98c93672f85b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "mysql":
        op.execute(
            """
            ALTER TABLE telemetry_instantaneous
            PARTITION BY RANGE (TO_DAYS(recorded_at)) (
                PARTITION p_historico VALUES LESS THAN (TO_DAYS('2026-01-01')),
                PARTITION p_2026_01 VALUES LESS THAN (TO_DAYS('2026-02-01')),
                PARTITION p_2026_02 VALUES LESS THAN (TO_DAYS('2026-03-01')),
                PARTITION p_2026_03 VALUES LESS THAN (TO_DAYS('2026-04-01')),
                PARTITION p_2026_04 VALUES LESS THAN (TO_DAYS('2026-05-01')),
                PARTITION p_2026_05 VALUES LESS THAN (TO_DAYS('2026-06-01')),
                PARTITION p_2026_06 VALUES LESS THAN (TO_DAYS('2026-07-01')),
                PARTITION p_2026_07 VALUES LESS THAN (TO_DAYS('2026-08-01')),
                PARTITION p_2026_08 VALUES LESS THAN (TO_DAYS('2026-09-01')),
                PARTITION p_2026_09 VALUES LESS THAN (TO_DAYS('2026-10-01')),
                PARTITION p_2026_10 VALUES LESS THAN (TO_DAYS('2026-11-01')),
                PARTITION p_2026_11 VALUES LESS THAN (TO_DAYS('2026-12-01')),
                PARTITION p_2026_12 VALUES LESS THAN (TO_DAYS('2027-01-01')),
                PARTITION p_futuro VALUES LESS THAN MAXVALUE
            )
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "mysql":
        op.execute("ALTER TABLE telemetry_instantaneous REMOVE PARTITIONING")
