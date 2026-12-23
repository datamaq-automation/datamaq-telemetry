"""tests/unit/test_refrescar_staging_asistencia_mensajes.py — Anonimización de la conversación de los casos (#325)."""

import gzip
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.infrastructure.sqlalchemy.models_asistencia import ConversacionAsistenciaModel, MensajeAsistenciaModel
from tests.helpers.esquema import crear_esquema
from tests.helpers.refresco_staging import RAIZ, SCRIPT, preparar_entorno_script

SQL = RAIZ / "scripts" / "sql" / "anonimizar_staging_asistencia_mensajes.sql"


def test_borra_el_texto_y_el_enlace_con_chatwoot_de_produccion():
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    ahora = datetime.now(timezone.utc)
    with sessionmaker(bind=engine)() as db:
        for id_, caso_id in (("con-caso", "c-1"), ("sin-terminar", None)):
            db.add(
                ConversacionAsistenciaModel(
                    id=id_,
                    caso_id=caso_id,
                    usuario_id="usr-1",
                    en_curso_de=None if caso_id else "usr-1",
                    atiende="asistente",
                    guion_json={"equipo": "Papelera Real"},
                    chatwoot_conversacion_id=7,
                    proximo_intento_en=ahora,
                    fallos=2,
                    creada_en=ahora,
                    actualizada_en=ahora,
                )
            )
            db.add(
                MensajeAsistenciaModel(
                    conversacion_id=id_,
                    autor="cliente",
                    texto="Llamar a Juana, de Papelera Real",
                    opciones_json=[{"titulo": "Papelera Real", "valor": "x"}],
                    entrega="pendiente",
                    chatwoot_mensaje_id=9,
                    creado_en=ahora,
                )
            )
        db.commit()
        db.connection().connection.driver_connection.executescript(SQL.read_text(encoding="utf-8"))
        db.expire_all()
        mensajes, conversaciones = db.query(MensajeAsistenciaModel).all(), db.query(ConversacionAsistenciaModel).all()
        assert len(mensajes) == len(conversaciones) == 2
        for m in mensajes:
            assert (m.texto, m.opciones_json, m.entrega) == ("Mensaje anonimizado", None, "entregado")
            assert m.chatwoot_mensaje_id is None
        for c in conversaciones:
            assert (c.guion_json, c.chatwoot_conversacion_id, c.proximo_intento_en, c.en_curso_de) == (None,) * 4
            assert (c.cerrada_en is None) is (c.caso_id is not None)


@pytest.mark.parametrize("tiene_tabla", [True, False])
def test_el_refresco_lo_aplica_solo_si_la_tabla_existe(tmp_path: Path, tiene_tabla: bool):
    mysql_stub = f"""
echo "mysql $*" >> "$LOG"
cat >> "$LOG"
if [[ "$*" == *"-N -B"* ]]; then echo "0"; fi
if [[ "$*" == *"LIKE 'asistencia_mensajes'"* ]]; then echo "{"asistencia_mensajes" if tiene_tabla else ""}"; fi
"""
    backups, log, _, env = preparar_entorno_script(tmp_path, mysql_stub=mysql_stub)
    (backups / "prod_reciente.sql.gz").write_bytes(gzip.compress(b"CREATE TABLE t(x INT);"))
    argumentos = [str(SCRIPT), "--db-staging", "datamaq_staging", "--salida", str(tmp_path / "e.json")]
    res = subprocess.run(argumentos, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert res.returncode == 0, res.stderr
    assert ("UPDATE asistencia_conversaciones" in log.read_text(encoding="utf-8")) is tiene_tabla
