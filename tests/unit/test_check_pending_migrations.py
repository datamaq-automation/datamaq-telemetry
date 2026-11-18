"""tests/unit/test_check_pending_migrations.py — Tests unitarios para scripts/check_pending_migrations.py (#259)."""

import json
from unittest.mock import MagicMock, patch

from scripts.check_pending_migrations import (
    evaluar_exclusividad_ddl,
    inspeccionar_migraciones,
    main,
    obtener_revisiones_pendientes,
)


class DummyRevision:
    def __init__(self, revision: str, down_revision: str | None = None, doc: str = "", module=None, path=None):
        self.revision = revision
        self.down_revision = down_revision
        self.doc = doc
        self.module = module
        self.path = path


def test_evaluar_exclusividad_ddl_por_atributo_modulo():
    mod = MagicMock()
    mod.REQUIRES_DOWNTIME = True
    rev = DummyRevision(revision="rev1", module=mod)

    exclusivo, motivo = evaluar_exclusividad_ddl(rev)
    assert exclusivo is True
    assert "declara REQUIRES_DOWNTIME" in motivo


def test_evaluar_exclusividad_ddl_por_patron_partition(tmp_path):
    mig_file = tmp_path / "mig_partition.py"
    mig_file.write_text(
        """
def upgrade() -> None:
    op.execute("ALTER TABLE telemetry_instantaneous PARTITION BY RANGE (TO_DAYS(recorded_at))")

def downgrade() -> None:
    pass
""",
        encoding="utf-8",
    )
    rev = DummyRevision(revision="rev_part", path=str(mig_file))

    exclusivo, motivo = evaluar_exclusividad_ddl(rev)
    assert exclusivo is True
    assert "PARTITION BY" in motivo


def test_evaluar_exclusividad_ddl_ignora_downgrade(tmp_path):
    mig_file = tmp_path / "mig_safe.py"
    mig_file.write_text(
        """
def upgrade() -> None:
    op.create_table("nueva_tabla", sa.Column("id", sa.Integer()))

def downgrade() -> None:
    op.drop_table("nueva_tabla")
""",
        encoding="utf-8",
    )
    rev = DummyRevision(revision="rev_safe", path=str(mig_file))

    exclusivo, motivo = evaluar_exclusividad_ddl(rev)
    assert exclusivo is False
    assert "segura para ejecución concurrente" in motivo


def test_obtener_revisiones_pendientes_al_dia():
    script_dir = MagicMock()
    heads = ["head_rev"]
    pendientes = obtener_revisiones_pendientes(script_dir, "head_rev", heads)
    assert pendientes == []


def test_obtener_revisiones_pendientes_con_diferencia():
    rev1 = DummyRevision("rev1", None)
    rev2 = DummyRevision("rev2", "rev1")
    rev3 = DummyRevision("rev3", "rev2")

    script_dir = MagicMock()
    script_dir.walk_revisions.return_value = [rev3, rev2, rev1]

    # Si la DB está en rev1, pendientes son rev3 y rev2
    pendientes = obtener_revisiones_pendientes(script_dir, "rev1", ["rev3"])
    assert [r.revision for r in pendientes] == ["rev3", "rev2"]

    # Si la DB no tiene revisiones (None)
    pendientes_todas = obtener_revisiones_pendientes(script_dir, None, ["rev3"])
    assert [r.revision for r in pendientes_todas] == ["rev3", "rev2", "rev1"]


def test_inspeccionar_migraciones_sin_pendientes(tmp_path):
    ini_file = tmp_path / "alembic.ini"
    ini_file.write_text("[alembic]\n", encoding="utf-8")

    with (
        patch("scripts.check_pending_migrations.Config"),
        patch("scripts.check_pending_migrations.ScriptDirectory") as mock_sd,
        patch("scripts.check_pending_migrations.create_engine") as mock_engine,
        patch("scripts.check_pending_migrations.MigrationContext") as mock_ctx,
    ):
        mock_sd_inst = MagicMock()
        mock_sd_inst.get_heads.return_value = ["rev_head"]
        mock_sd.from_config.return_value = mock_sd_inst

        conn_mock = MagicMock()
        mock_engine.return_value.connect.return_value.__enter__.return_value = conn_mock
        mock_ctx.configure.return_value.get_current_revision.return_value = "rev_head"

        resultado = inspeccionar_migraciones(alembic_ini_path=str(ini_file), db_url="sqlite:///:memory:")

    assert resultado["pending_count"] == 0
    assert resultado["requires_exclusive_ddl"] is False
    assert resultado["current_revision"] == "rev_head"


def test_main_cli_flags(capsys):
    with patch("scripts.check_pending_migrations.inspeccionar_migraciones") as mock_inspect:
        mock_inspect.return_value = {
            "current_revision": "rev1",
            "head_revisions": ["rev2"],
            "pending_count": 1,
            "pending_revisions": [{"revision": "rev2", "requires_exclusive_ddl": False}],
            "requires_exclusive_ddl": False,
            "reason": "1 migración pendiente",
        }

        # Con --has-pending debe salir con 0 porque hay pendientes
        with patch("sys.argv", ["check_pending_migrations.py", "--has-pending"]):
            code = main()
            assert code == 0

        captured1 = capsys.readouterr()
        data1 = json.loads(captured1.out)
        assert data1["pending_count"] == 1

        # Con --requires-exclusive-ddl debe salir con 1 porque no requiere exclusividad
        with patch("sys.argv", ["check_pending_migrations.py", "--requires-exclusive-ddl"]):
            code = main()
            assert code == 1

        captured2 = capsys.readouterr()
        data2 = json.loads(captured2.out)
        assert data2["requires_exclusive_ddl"] is False
