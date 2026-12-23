"""tests/unit/test_refrescar_staging.py — Tests de anonimización y refresco de staging (#407)."""

import gzip
import hashlib
import json
import os
import re
import sqlite3
import subprocess
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.infrastructure.sqlalchemy.models import (
    AuditLogModel,
    CambioContraseniaValidacionModel,
    DeviceModel,
    DispositivoConfiableModel,
    FacilityModel,
    OrganizationModel,
    UserModel,
)
from src.infrastructure.sqlalchemy.models_asistencia import CasoAsistenciaModel
from src.infrastructure.sqlalchemy.models_asistente import AuditAsistenteConsentimientoModel
from src.infrastructure.sqlalchemy.models_auditoria import (
    AuditoriaChangeContraseniaModel,
    AuditoriaChangesTIModel,
)
from src.infrastructure.sqlalchemy.models_facturas import FacturaDistribuidoraModel
from src.infrastructure.sqlalchemy.models_parametros_regulatorios import (
    FacturaVerificadaModel,
    ParametroRegulatorioModel,
    TarifaCapacidadModel,
)
from src.infrastructure.sqlalchemy.models_tokens_mcp import TokenAccesoPersonalModel
from src.infrastructure.sqlalchemy.oauth_models import (
    OAuthClientModel,
    OAuthCodeModel,
    OAuthRefreshTokenModel,
)
from src.infrastructure.sqlalchemy.repositories.asistencia_casos_repository import MySQLCasosAsistenciaRepository
from tests.helpers.esquema import crear_esquema

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "refrescar_staging.sh"
SQL_ANON = RAIZ / "scripts" / "sql" / "anonimizar_staging.sql"
SQL_ANON_ASISTENCIA = RAIZ / "scripts" / "sql" / "anonimizar_staging_asistencia.sql"
SQL_VERIF = RAIZ / "scripts" / "sql" / "verificar_anonimizacion_staging.sql"


def _registrar_funciones_mysql_en_sqlite(conn: sqlite3.Connection) -> None:
    """Registra funciones escalares de MySQL usadas en anonimizar_staging.sql sobre SQLite."""
    conn.create_function("SHA2", 2, lambda s, bits: hashlib.sha256(str(s).encode("utf-8")).hexdigest())
    conn.create_function(
        "CONCAT", -1, lambda *args: "" if any(a is None for a in args) else "".join(str(a) for a in args)
    )
    conn.create_function("SUBSTRING", 3, lambda s, pos, length: str(s)[pos - 1 : pos - 1 + length])
    conn.create_function("CONV", 3, lambda n, from_b, to_b: str(int(str(n), int(from_b))))
    conn.create_function("MOD", 2, lambda a, b: int(a) % int(b))
    conn.create_function("LPAD", 3, lambda s, n, pad: str(s).rjust(int(n), str(pad))[: int(n)])
    conn.create_function("NOW", 0, lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))


def _sembrar_datos_sensibles(db: Session) -> None:
    ahora = datetime.now(timezone.utc)
    db.add(
        OrganizationModel(
            id="org-1",
            nombre="Papelera Real S.A.",
            cuit="30712345678",
            email_contacto="gerencia@papelerareal.com.ar",
            telefono_contacto="+5491155551234",
        )
    )
    db.add(
        FacilityModel(
            id="fac-1",
            organization_id="org-1",
            name="Planta Avellaneda Real",
            address="Av. Mitre 1234, Avellaneda",
            latitude=Decimal("-34.66123456"),
            longitude=Decimal("-58.36543210"),
            layout_svg_url="https://cdn.prod/layouts/real.svg",
        )
    )
    db.add(
        DeviceModel(
            id="dev-1",
            facility_id="fac-1",
            device_uid="AABBCCDDEEFF",
            serial_number="REAL-SN-998877",
            name="Tablero Principal Papelera",
            tag_location="Subestación Norte Real",
        )
    )
    db.add(
        UserModel(
            id="usr-1",
            username="carlos.perez@papelerareal.com.ar",
            password_hash="$2b$12$realhashproduccionsecreto",
            role="admin",
            is_active=True,
            totp_secret="JBSWY3DPEHPK3PXP",
            totp_enabled=True,
            totp_backup_codes=["111111", "222222"],
            organization_id="org-1",
        )
    )
    db.add(
        DispositivoConfiableModel(
            id="dc-1",
            usuario_id="usr-1",
            token_hash="hash_confiable_real_prod_1234",
            nombre_dispositivo="MacBook Carlos",
            user_agent="Mozilla/5.0 RealProd",
            ip_origen="198.51.100.56",
            expira_en=ahora + timedelta(days=30),
            revocado=False,
        )
    )
    db.add(
        CambioContraseniaValidacionModel(
            usuario_id="usr-1",
            codigo_hash="hash_otp_real_prod_9999",
            ttl_expira=ahora + timedelta(minutes=10),
        )
    )
    db.add(
        TokenAccesoPersonalModel(
            id="pat-1",
            usuario_id="usr-1",
            nombre="Claude Prod Token",
            prefijo="dmk_live_real123",
            token_hash="hash_pat_real_prod_abcd",
            expira_en=ahora + timedelta(days=30),
        )
    )
    db.add(
        OAuthClientModel(
            client_id="client_real_prod_123",
            client_name="Conector Prod Real",
            redirect_uris="https://app.datamaq.com.ar/cb",
        )
    )
    db.add(
        OAuthCodeModel(
            code_hash="oauth_code_real_prod",
            client_id="client_real_prod_123",
            user_id="usr-1",
            redirect_uri="https://app.datamaq.com.ar/cb",
            code_challenge="challenge_real_prod",
            expires_at=ahora + timedelta(minutes=5),
            used=False,
        )
    )
    db.add(
        OAuthRefreshTokenModel(
            token_hash="oauth_refresh_real_prod",
            client_id="client_real_prod_123",
            user_id="usr-1",
            expires_at=ahora + timedelta(days=30),
        )
    )
    db.add(
        TarifaCapacidadModel(
            distribuidora="EDELAP",
            tarifa="T3-MT",
            periodo="2026-01",
            vigencia_desde=date(2026, 1, 1),
            importe_capacidad_convenida_ars=Decimal("1000.00"),
            csc_kw=Decimal("100.00"),
            fuente_archivo="Papelera Real - EDELAP/2026-01.pdf",
            fuente_metodo="pdf",
        )
    )
    db.add(
        FacturaVerificadaModel(
            planta_id="fac-1",
            distribuidora="EDELAP",
            tarifa="T3-MT",
            periodo="2026-01",
            adquirida_kw=Decimal("90.00"),
            fuente_archivo="Papelera Real - EDELAP/2026-01.pdf",
            fuente_metodo="pdf",
        )
    )
    db.add(
        ParametroRegulatorioModel(
            clave="factor_potencia_min",
            valor=Decimal("0.9500"),
            distribuidora="EDELAP",
            fuente_archivo="Papelera Real - EDELAP/2026-01.pdf",
            fuente_metodo="pdf",
        )
    )
    db.add(
        FacturaDistribuidoraModel(
            distribuidora="EDELAP",
            organizacion_id="org-1",
            planta_id="fac-1",
            acometida_id="ac-1",
            periodo_facturacion="2026-01",
            numero_liquidacion="LIQ-REAL-998877",
            csc_kw=Decimal("100.00"),
            adquirida_kw=Decimal("90.00"),
            cargos_potencia_ars=Decimal("1000.00"),
            cargos_energia_ars=Decimal("2000.00"),
            recargo_exceso_ars=Decimal("0.00"),
            otros_cargos_impuestos_ars=Decimal("500.00"),
            total_facturado_ars=Decimal("3500.00"),
            metodo_ingesta="pdf",
            archivo_adjunto_hash="hash_pdf_real_prod",
        )
    )
    db.add(
        AuditLogModel(
            id="aud-1",
            actor_usuario_id="usr-1",
            actor_email="carlos.perez@papelerareal.com.ar",
            actor_ip="198.51.100.56",
            actor_user_agent="Mozilla/5.0 RealProd",
            categoria="auth",
            accion="login",
            resultado="ok",
        )
    )
    db.add(
        AuditoriaChangeContraseniaModel(
            usuario_id="usr-1",
            ip="198.51.100.56",
            user_agent="Mozilla/5.0 RealProd",
            estado="ok",
        )
    )
    db.add(
        AuditoriaChangesTIModel(
            device_id="dev-1",
            tipo_cambio="polaridad",
            usuario="carlos.perez@papelerareal.com.ar",
        )
    )
    db.add(
        AuditAsistenteConsentimientoModel(
            id="cons-1",
            usuario_id="usr-1",
            organizacion_id="org-1",
            consentimiento_otorgado=True,
            ip_address="198.51.100.56",
            user_agent="Mozilla/5.0 RealProd",
        )
    )
    db.commit()


def test_sql_anonimizacion_y_verificacion_eliminan_datos_sensibles():
    """Con datos sembrados conocidos, el SQL anonimiza todo de forma determinista y la verificación pasa."""
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    with sessionmaker(bind=engine)() as db:
        _sembrar_datos_sensibles(db)

    raw_conn = engine.raw_connection()
    try:
        sqlite_conn = raw_conn.driver_connection
        assert sqlite_conn is not None
        _registrar_funciones_mysql_en_sqlite(sqlite_conn)

        verif_sql = SQL_VERIF.read_text(encoding="utf-8")
        # Antes de anonimizar debe detectar violaciones (> 0)
        violaciones_antes = sqlite_conn.execute(verif_sql).fetchone()[0]
        assert violaciones_antes > 0

        anon_sql = SQL_ANON.read_text(encoding="utf-8")
        anon_sql = re.sub(r"^SET @anon_salt = .*;$", "", anon_sql, flags=re.MULTILINE)
        anon_sql = anon_sql.replace("@anon_salt", "'salt_prueba_determinista_407'")
        sqlite_conn.executescript(anon_sql)

        violaciones_despues = sqlite_conn.execute(verif_sql).fetchone()[0]
        assert violaciones_despues == 0

        # Verificar que ningún valor sensible de producción sobrevivió y que hay determinismo
        usuario = sqlite_conn.execute(
            "SELECT username, password_hash, totp_secret, totp_enabled, totp_backup_codes FROM users WHERE id='usr-1'"
        ).fetchone()
        assert usuario[0].startswith("user_") and usuario[0].endswith("@staging.invalid")
        assert "papelerareal" not in usuario[0]
        assert usuario[1].startswith("$anon$")
        assert usuario[2] is None and usuario[3] == 0 and usuario[4] is None

        # Mismo email en users, audit_logs y auditoria_cambios_ti produce el mismo hash determinista
        actor_email = sqlite_conn.execute("SELECT actor_email, actor_ip, actor_user_agent FROM audit_logs").fetchone()
        ti_usuario = sqlite_conn.execute("SELECT usuario FROM auditoria_cambios_ti").fetchone()[0]
        assert actor_email[0] == usuario[0] == ti_usuario
        assert actor_email[1].startswith("10.") and actor_email[2] == "staging-anon"

        # OAuth determinismo y revocación
        cli = sqlite_conn.execute("SELECT client_id FROM oauth_clients").fetchone()[0]
        cli_code = sqlite_conn.execute("SELECT client_id, used FROM oauth_codes").fetchone()
        cli_ref = sqlite_conn.execute("SELECT client_id, revoked_at FROM oauth_refresh_tokens").fetchone()
        assert cli.startswith("anon_cli_") and cli == cli_code[0] == cli_ref[0]
        assert cli_code[1] == 1 and cli_ref[1] is not None

        # Organizaciones, plantas y facturas sin datos reales ni rutas de PDFs
        org = sqlite_conn.execute(
            "SELECT nombre, cuit, email_contacto, telefono_contacto FROM organizations"
        ).fetchone()
        assert all("papelerareal" not in str(v).lower() and "30712345678" not in str(v) for v in org)
        fac = sqlite_conn.execute("SELECT name, address, latitude, longitude FROM facilities").fetchone()
        assert "Avellaneda" not in fac[0] and "Mitre" not in fac[1]
        assert float(fac[2]) != pytest.approx(-34.66123456)
        assert float(fac[3]) != pytest.approx(-58.36543210)
        fa = sqlite_conn.execute("SELECT fuente_archivo FROM factura_verificada").fetchone()[0]
        assert fa.startswith("anon/") and fa.endswith(".pdf") and "Papelera" not in fa

        # Devices conserva id y device_uid (MAC/YAML) pero anonimiza name/tag/serial
        dev = sqlite_conn.execute("SELECT id, device_uid, name, serial_number, tag_location FROM devices").fetchone()
        assert (dev[0], dev[1]) == ("dev-1", "AABBCCDDEEFF")
        assert "Papelera" not in dev[2] and "REAL-SN" not in dev[3] and "Real" not in dev[4]
    finally:
        raw_conn.close()


def _preparar_entorno_script(tmp_path: Path, *, mysql_stub: str) -> tuple[Path, Path, Path, dict[str, str]]:
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    backups = tmp_path / "backups"
    backups.mkdir()
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")

    for cmd in ("ionice", "nice"):
        p = stubs / cmd
        p.write_text(f'#!/usr/bin/env bash\necho "{cmd} $*" >> "$LOG"\nexec "${{@:3}}"\n', encoding="utf-8")
        p.chmod(0o755)

    p_mysql = stubs / "mysql"
    p_mysql.write_text(f"#!/usr/bin/env bash\n{mysql_stub}\n", encoding="utf-8")
    p_mysql.chmod(0o755)

    p_dump = stubs / "mysqldump"
    p_dump.write_text(
        '#!/usr/bin/env bash\necho "mysqldump $*" >> "$LOG"\necho "-- dump simulado"\n',
        encoding="utf-8",
    )
    p_dump.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{stubs}:{env['PATH']}"
    env["LOG"] = str(log)
    env["BACKUP_DIR"] = str(backups)
    return backups, log, stubs, env


def test_refrescar_staging_reutiliza_dump_reciente_limpia_temporal_y_registra_evidencia(tmp_path: Path):
    mysql_stub = """
echo "mysql $*" >> "$LOG"
cat > /dev/null
if [[ "$*" == *"-N -B"* ]]; then
    echo "0"
fi
"""
    backups, log, _, env = _preparar_entorno_script(tmp_path, mysql_stub=mysql_stub)
    dump = backups / "prod_reciente.sql.gz"
    dump.write_bytes(gzip.compress(b"CREATE TABLE t(x INT);"))
    informe_path = tmp_path / "evidencia.json"

    res = subprocess.run(
        [str(SCRIPT), "--db-staging", "datamaq_staging", "--salida", str(informe_path)],
        env=env,
        capture_output=True,
        text=True,
    )

    assert res.returncode == 0, res.stderr
    evidencia = json.loads(informe_path.read_text(encoding="utf-8"))
    assert evidencia["resultado"] == "ok"
    assert evidencia["reutilizo_dump_24h"] is True
    assert evidencia["verificacion_anonimizacion_ok"] is True
    assert evidencia["pdfs_copiados"] is False
    assert evidencia["tamano_restaurado_bytes"] == dump.stat().st_size
    assert evidencia["duracion_s"] >= 0

    calls = log.read_text(encoding="utf-8")
    assert "CREATE DATABASE `staging_tmp_" in calls
    assert "DROP DATABASE IF EXISTS `staging_tmp_" in calls
    assert "DROP DATABASE IF EXISTS `datamaq_staging`" in calls
    assert "ionice -c 3" in calls or "nice -n 19" in calls


def test_refrescar_staging_aborta_y_limpia_temporal_con_trap_si_falla_verificacion(tmp_path: Path):
    mysql_stub = """
echo "mysql $*" >> "$LOG"
cat > /dev/null
if [[ "$*" == *"-N -B"* ]]; then
    echo "3"
fi
"""
    backups, log, _, env = _preparar_entorno_script(tmp_path, mysql_stub=mysql_stub)
    dump = backups / "prod_reciente.sql.gz"
    dump.write_bytes(gzip.compress(b"CREATE TABLE t(x INT);"))
    informe_path = tmp_path / "evidencia_fallo.json"

    res = subprocess.run(
        [str(SCRIPT), "--db-staging", "datamaq_staging", "--salida", str(informe_path)],
        env=env,
        capture_output=True,
        text=True,
    )

    assert res.returncode != 0
    evidencia = json.loads(informe_path.read_text(encoding="utf-8"))
    assert evidencia["resultado"] == "error"
    assert evidencia["verificacion_anonimizacion_ok"] is False
    assert "violaciones=3" in (evidencia["motivo"] or "")

    calls = log.read_text(encoding="utf-8")
    # Nunca debe haber tocado datamaq_staging y trap debe haber borrado staging_tmp_*
    assert "DROP DATABASE IF EXISTS `datamaq_staging`" not in calls
    assert "DROP DATABASE IF EXISTS `staging_tmp_" in calls


def test_refrescar_staging_genera_dump_si_no_hay_uno_menor_a_24h(tmp_path: Path):
    mysql_stub = """
echo "mysql $*" >> "$LOG"
cat > /dev/null
if [[ "$*" == *"-N -B"* ]]; then
    echo "0"
fi
"""
    backups, log, _, env = _preparar_entorno_script(tmp_path, mysql_stub=mysql_stub)
    dump_viejo = backups / "prod_viejo.sql.gz"
    dump_viejo.write_bytes(gzip.compress(b"CREATE TABLE t(x INT);"))
    hace_48h = (datetime.now(timezone.utc) - timedelta(hours=48)).timestamp()
    os.utime(dump_viejo, (hace_48h, hace_48h))
    informe_path = tmp_path / "evidencia_nuevo_dump.json"

    res = subprocess.run(
        [
            str(SCRIPT),
            "--db-staging",
            "datamaq_staging",
            "--db-prod",
            "datamaq_prod",
            "--salida",
            str(informe_path),
        ],
        env=env,
        capture_output=True,
        text=True,
    )

    assert res.returncode == 0, res.stderr
    evidencia = json.loads(informe_path.read_text(encoding="utf-8"))
    assert evidencia["resultado"] == "ok"
    assert evidencia["reutilizo_dump_24h"] is False
    assert "prod_refresco_" in evidencia["dump_usado"]
    calls = log.read_text(encoding="utf-8")
    assert "--single-transaction --routines --triggers datamaq_prod" in calls


def test_anonimizacion_de_asistencia_borra_el_texto_libre_y_el_diagnostico():
    engine = create_engine("sqlite://")
    crear_esquema(engine)
    ahora = datetime.now(timezone.utc)
    with sessionmaker(bind=engine)() as db:
        db.add(
            CasoAsistenciaModel(
                id="caso-1",
                planta_id="p-1",
                dispositivo_nombre="Papelera Real",
                motivo="otro",
                estado="abierto",
                descripcion="Llamar a Juan, de Papelera Real",
                diagnostico_json={"hallazgos": [{"texto": "Papelera Real"}]},
                usuario_id="usr-1",
                clave_envio="clave-1",
                aviso="enviado",
                creado_en=ahora,
                actualizado_en=ahora,
            )
        )
        db.commit()
        db.connection().connection.driver_connection.executescript(SQL_ANON_ASISTENCIA.read_text(encoding="utf-8"))
        fila = db.connection().exec_driver_sql("SELECT * FROM asistencia_casos").one()
        assert "Papelera" not in str(fila)
        # El caso anonimizado se tiene que poder abrir en staging.
        db.expire_all()
        assert MySQLCasosAsistenciaRepository(db).obtener("caso-1").diagnostico.hallazgos == ()


@pytest.mark.parametrize("tiene_tabla", [True, False])
def test_refrescar_staging_anonimiza_asistencia_solo_si_la_tabla_existe(tmp_path: Path, tiene_tabla: bool):
    mysql_stub = f"""
echo "mysql $*" >> "$LOG"
cat >> "$LOG"
if [[ "$*" == *"-N -B"* ]]; then echo "0"; fi
if [[ "$*" == *"SHOW TABLES"* ]]; then echo "{"asistencia_casos" if tiene_tabla else ""}"; fi
"""
    backups, log, _, env = _preparar_entorno_script(tmp_path, mysql_stub=mysql_stub)
    (backups / "prod_reciente.sql.gz").write_bytes(gzip.compress(b"CREATE TABLE t(x INT);"))
    argumentos = [str(SCRIPT), "--db-staging", "datamaq_staging", "--salida", str(tmp_path / "e.json")]
    res = subprocess.run(argumentos, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert res.returncode == 0, res.stderr
    assert ("UPDATE asistencia_casos" in log.read_text(encoding="utf-8")) is tiene_tabla


def test_refrescar_staging_se_corta_si_falla_la_anonimizacion_de_asistencia(tmp_path: Path):
    mysql_stub = """
echo "mysql $*" >> "$LOG"
if [[ "$*" == *"SHOW TABLES"* ]]; then echo "asistencia_casos"; exit 0; fi
if grep -q "UPDATE asistencia_casos"; then exit 1; fi
if [[ "$*" == *"-N -B"* ]]; then echo "0"; fi
"""
    backups, log, _, env = _preparar_entorno_script(tmp_path, mysql_stub=mysql_stub)
    (backups / "prod_reciente.sql.gz").write_bytes(gzip.compress(b"CREATE TABLE t(x INT);"))
    argumentos = [str(SCRIPT), "--db-staging", "datamaq_staging", "--salida", str(tmp_path / "e.json")]
    res = subprocess.run(argumentos, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert res.returncode != 0
    llamadas = log.read_text(encoding="utf-8")
    assert "`datamaq_staging`" not in llamadas  # staging queda como estaba
    assert "DROP DATABASE IF EXISTS `staging_tmp_" in llamadas
