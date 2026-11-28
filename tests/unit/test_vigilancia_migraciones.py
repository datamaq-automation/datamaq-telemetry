"""tests/unit/test_vigilancia_migraciones.py — Tests de vigilancia de migraciones (#394)."""

from pathlib import Path
from unittest.mock import MagicMock

from scripts.vigilar_migraciones import (
    analizar_migracion_ast,
    verificar_cabeza_unica,
    verificar_inmutabilidad_down_revision,
)


def test_migracion_con_drop_column_sin_marca_falla_y_con_marca_pasa():
    sin_marca = "def upgrade(): op.drop_column('t', 'col')\ndef downgrade(): op.add_column('t', ...)"
    errs = analizar_migracion_ast(sin_marca)
    assert len(errs) == 1 and "op.drop_column" in errs[0] and "CONTRACCION = True" in errs[0]
    con_marca = "CONTRACCION = True\n" + sin_marca
    assert analizar_migracion_ast(con_marca) == []


def test_migracion_con_drop_table_sin_marca_falla_y_con_marca_pasa():
    sin_marca = "def upgrade(): op.drop_table('vieja')"
    assert len(analizar_migracion_ast(sin_marca)) == 1
    assert analizar_migracion_ast("CONTRACCION = True\n" + sin_marca) == []


def test_migracion_con_rename_table_falla():
    errs = analizar_migracion_ast("def upgrade(): op.rename_table('a', 'b')")
    assert len(errs) == 1 and "op.rename_table" in errs[0]


def test_migracion_con_alter_column_renombre_y_tipo_falla():
    err_renombre = analizar_migracion_ast("def upgrade(): op.alter_column('t', 'c', new_column_name='c2')")
    assert len(err_renombre) == 1 and "new_column_name" in err_renombre[0]
    err_tipo = analizar_migracion_ast("def upgrade(): op.alter_column('t', 'c', type_=sa.BigInteger())")
    assert len(err_tipo) == 1 and "Cambio de tipo" in err_tipo[0]


def test_migracion_con_alter_column_nullable_restrictivo_falla_sin_default():
    err_sin_def = analizar_migracion_ast("def upgrade(): op.alter_column('t', 'c', nullable=False)")
    assert len(err_sin_def) == 1 and "nullable=False" in err_sin_def[0]
    con_def = "def upgrade(): op.alter_column('t', 'c', nullable=False, server_default='N/A')"
    assert analizar_migracion_ast(con_def) == []


def test_migracion_con_sql_raw_destructivo_falla():
    errs = analizar_migracion_ast("def upgrade(): op.execute('ALTER TABLE t DROP COLUMN col')")
    assert len(errs) == 1 and "SQL destructivo" in errs[0]


def test_migracion_expansion_pura_pasa():
    codigo = """
def upgrade():
    op.add_column('t', sa.Column('c', sa.String(10), nullable=True))
    op.create_table('n', sa.Column('id', sa.Integer, primary_key=True))
def downgrade():
    op.drop_table('n')
    op.drop_column('t', 'c')
"""
    assert analizar_migracion_ast(codigo) == []


def test_verificar_cabeza_unica_detecta_multiples_heads(monkeypatch):
    import alembic.script

    mock_script = MagicMock()
    mock_script.get_heads.return_value = ["rev1", "rev2"]
    monkeypatch.setattr(alembic.script.ScriptDirectory, "from_config", lambda cfg: mock_script)
    errs = verificar_cabeza_unica(Path("alembic.ini"))
    assert len(errs) == 1 and "Múltiples cabezas" in errs[0]


def test_verificar_inmutabilidad_down_revision_detecta_cambios(monkeypatch, tmp_path):
    import subprocess

    loc = tmp_path / "alembic" / "versions" / "1_test.py"
    loc.parent.mkdir(parents=True)
    loc.write_text("down_revision = 'rev_mod'\n")

    def mock_run(cmd, cwd, capture_output=False, text=False):
        res = MagicMock()
        res.returncode = 0
        if cmd[1] == "ls-tree":
            res.stdout = "alembic/versions/1_test.py\n"
        elif cmd[1] == "show":
            res.stdout = "down_revision = 'rev_base'\n"
        return res

    monkeypatch.setattr(subprocess, "run", mock_run)
    errs = verificar_inmutabilidad_down_revision(tmp_path, ref_base="origin/main")
    assert len(errs) == 1 and "cambió down_revision" in errs[0]
