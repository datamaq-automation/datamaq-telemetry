#!/usr/bin/env python3
"""Alta rápida de planta, Smart Plus, Automate y la máquina o línea que mide el Smart Plus.

Una línea (varias máquinas con un solo punto de medición) se da de alta como una máquina única.
La máquina queda vinculada al Smart Plus (marcha) y al Automate (producción). `--unidad` nombra lo que cuenta
el Automate; sin ella no se declara ninguna.

Uso:
  python3 scripts/provision_confeccionadora.py \\
      --smartplus-mac AABBCCDDEEFF \\
      --automate-id 112233445566 \\
      [--org "Cliente Confecciones"] \\
      [--planta "Planta Principal"] \\
      [--maquina "Línea de producción"] \\
      [--umbral-marcha-w 100] \\
      [--unidad bolsas] \\
      [--dry-run]
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.application.dtos.dispositivo_dto import DispositivoCreateDTO, DispositivoUpdateDTO  # noqa: E402
from src.application.dtos.maquina_dto import MaquinaCreateDTO, MaquinaUpdateDTO  # noqa: E402
from src.application.use_cases.gestionar_dispositivos import GestionarDispositivosUseCase  # noqa: E402
from src.application.use_cases.gestionar_maquinas import GestionarMaquinasUseCase  # noqa: E402
from src.application.use_cases.vincular_automate_maquina import VincularAutomateMaquinaUseCase  # noqa: E402
from src.domain.telemetria.value_objects import MacAddress  # noqa: E402
from src.infrastructure.sqlalchemy.database import get_session_factory  # noqa: E402
from src.infrastructure.sqlalchemy.models import FacilityModel, OrganizationModel  # noqa: E402
from src.infrastructure.sqlalchemy.mysql_repositories import (  # noqa: E402
    MySQLDispositivosRepository,
    MySQLMaquinasRepository,
    MySQLTelemetriaRepository,
)
from src.infrastructure.yaml.repositories.organizaciones_repository import (  # noqa: E402
    YamlOrganizacionesRepository,
)

MAQUINA_POR_DEFECTO = "Línea de producción"
UMBRAL_MARCHA_W_POR_DEFECTO = 100.0


def _normalizar_mac(mac: str) -> str:
    limpio = mac.replace(":", "").replace("-", "").upper()
    if len(limpio) < 12:
        limpio = limpio.zfill(12)
    elif len(limpio) > 12:
        limpio = limpio[-12:]
    return limpio


def _exigir_planta_libre_o_propia(repo_devs: Any, macs: list[str], planta_id: str) -> None:
    """Corta antes de escribir si algún equipo ya está en otra planta: el alta no mueve equipos (#536)."""
    for mac in macs:
        dev = repo_devs.obtener_por_uid(MacAddress(_normalizar_mac(mac)))
        if dev and dev.planta_id and dev.planta_id != planta_id:
            print(
                f"[!] El equipo {_normalizar_mac(mac)} ya está en otra planta ({dev.planta_id}). No se modificó nada. "
                "Revisá la MAC o reasignalo explícitamente antes de repetir el alta.",
                file=sys.stderr,
            )
            sys.exit(1)


def _asignar_planta_si_falta(use_case_devs: Any, dev: Any, planta_id: str, dry_run: bool) -> None:
    """Un equipo que publicó antes del alta queda auto-registrado sin planta (#536)."""
    if dev.planta_id:
        return
    if dry_run:
        print(f"[DRY] Asignaría la planta al equipo {dev.device_uid.valor} (auto-registrado sin planta)")
        return
    use_case_devs.actualizar_dispositivo(dev.id, DispositivoUpdateDTO.model_validate({"planta_id": planta_id}))
    print(f"[+] Equipo {dev.device_uid.valor} auto-registrado sin planta: planta asignada")


def _salir(mensaje: str) -> None:
    print(f"[!] {mensaje}", file=sys.stderr)
    sys.exit(1)


def _revisar_maquina(repo_devs: Any, repo_maquinas: Any, smartplus_mac: str, org_id: str, nombre: str) -> Any:
    """La máquina ya vinculada al medidor, o None. Corta antes de escribir si el nombre y el medidor no concuerdan."""
    medidor = repo_devs.obtener_por_uid(MacAddress(_normalizar_mac(smartplus_mac)))
    propia = repo_maquinas.obtener_por_dispositivo_id(medidor.id) if medidor else None
    if propia is not None:
        if propia.nombre != nombre:
            _salir(f"El medidor ya mide la máquina '{propia.nombre}'. Repetí con --maquina '{propia.nombre}'.")
        return propia
    if any(m.nombre == nombre for m in repo_maquinas.listar(organizacion_id=org_id)):
        _salir(f"La máquina '{nombre}' ya existe vinculada a otro equipo. Revisá la MAC del Smart Plus.")
    return None


def _revisar_vinculo(repo_devs: Any, repo_maquinas: Any, maquina: Any, automate_id: str) -> None:
    """Corta antes de escribir: el alta no reemplaza ni mueve un Automate ya vinculado (#547)."""
    automate = repo_devs.obtener_por_uid(MacAddress(_normalizar_mac(automate_id)))
    if maquina is not None and maquina.automate_dispositivo_id is not None:
        if automate is None or automate.id != maquina.automate_dispositivo_id:
            _salir(f"La máquina '{maquina.nombre}' ya tiene otro Automate vinculado. Revisá la MAC del Automate.")
    ocupante = repo_maquinas.obtener_por_automate_id(automate.id) if automate else None
    if ocupante is not None and (maquina is None or ocupante.id != maquina.id):
        _salir(f"El Automate ya está vinculado a la máquina '{ocupante.nombre}'. Revisá la MAC del Automate.")


def _vincular_automate(use_case: Any, maquina: Any, automate_dev_id: str, unidad: str | None, dry_run: bool) -> None:
    """Idempotente, también sobre una máquina anterior al vínculo (#547)."""
    actual = (maquina.automate_dispositivo_id, maquina.unidad_produccion) if maquina else (None, None)
    nueva_unidad = unidad or actual[1]
    detalle = f"unidad {nueva_unidad}" if nueva_unidad else "sin unidad declarada"
    if actual == (automate_dev_id, nueva_unidad):
        print(f"[=] Automate ya vinculado a la máquina, {detalle}")
    elif dry_run:
        print(f"[DRY] Vincularía el Automate a la máquina, {detalle}")
    else:
        use_case.ejecutar(maquina.id, automate_dev_id, unidad)
        print(f"[+] Automate vinculado a la máquina '{maquina.nombre}', {detalle}")


def _ajustar_umbral(use_case_maquinas: Any, maquina: Any, umbral_w: float | None, dry_run: bool) -> None:
    """Sin umbral indicado se respeta el que haya (puede estar calibrado); si falta, va el de defecto."""
    nuevo = umbral_w
    if nuevo is None:
        nuevo = UMBRAL_MARCHA_W_POR_DEFECTO if maquina.umbral_marcha_w is None else maquina.umbral_marcha_w
    if maquina.umbral_marcha_w == nuevo:
        print(f"[=] Máquina existente: '{maquina.nombre}' ({maquina.id}), umbral de marcha {nuevo:g} W")
    elif dry_run:
        print(f"[DRY] Cambiaría el umbral de marcha de '{maquina.nombre}' a {nuevo:g} W")
    else:
        use_case_maquinas.actualizar_maquina(maquina.id, MaquinaUpdateDTO.model_validate({"umbral_marcha_w": nuevo}))
        print(f"[+] Umbral de marcha de '{maquina.nombre}': {nuevo:g} W")


def provisionar_planta_y_maquina(
    smartplus_mac: str,
    automate_id: str,
    org_nombre: str = "Cliente Confecciones",
    planta_nombre: str = "Planta Principal",
    maquina_nombre: str = MAQUINA_POR_DEFECTO,
    dry_run: bool = False,
    session_factory: Callable[[], Session] | None = None,
    repo_orgs: Any = None,
    umbral_marcha_w: float | None = None,
    unidad: str | None = None,
) -> None:
    """Alta de planta, Smart Plus, Automate y máquina. Idempotente.

    `session_factory` y `repo_orgs` se inyectan en las pruebas. Por defecto, la base de la configuración y el
    YAML de organizaciones: en producción no se pasan.
    """
    if umbral_marcha_w is not None and not (math.isfinite(umbral_marcha_w) and umbral_marcha_w > 0):
        _salir("El umbral de marcha tiene que ser un número de watts mayor que cero.")
    unidad = unidad.strip() if unidad is not None else None
    if unidad is not None and not 0 < len(unidad) <= 20:
        _salir("La unidad de producción tiene que tener entre 1 y 20 caracteres.")
    session_factory = session_factory or get_session_factory()
    db = session_factory()
    try:
        repo_orgs = repo_orgs if repo_orgs is not None else YamlOrganizacionesRepository()
        repo_devs = MySQLDispositivosRepository(db)
        repo_maquinas = MySQLMaquinasRepository(db)

        use_case_devs = GestionarDispositivosUseCase(
            repo_dispositivos=repo_devs,
            repo_organizaciones=repo_orgs,
        )
        use_case_maquinas = GestionarMaquinasUseCase(
            repo_maquinas=repo_maquinas,
            repo_telemetria=MySQLTelemetriaRepository(db),
            repo_dispositivos=repo_devs,
        )

        # 1 y 2. Organización y planta: declaradas en data/organizaciones.yml (no se crean por script)
        org = next((o for o in repo_orgs.listar_organizaciones() if o.nombre == org_nombre), None)
        if org is None:
            print(f"[!] La organización '{org_nombre}' no está en data/organizaciones.yml", file=sys.stderr)
            sys.exit(1)
        org_id = org.id
        planta = next((p for p in repo_orgs.listar_plantas(organizacion_id=org_id) if p.nombre == planta_nombre), None)
        if planta is None:
            print(f"[!] La planta '{planta_nombre}' no está declarada bajo '{org_nombre}' en el YAML", file=sys.stderr)
            sys.exit(1)
        planta_id = planta.id
        print(f"[=] Organización '{org_nombre}' ({org_id}) y planta '{planta_nombre}' ({planta_id}) en YAML")
        _exigir_planta_libre_o_propia(repo_devs, [smartplus_mac, automate_id], planta_id)
        maq = _revisar_maquina(repo_devs, repo_maquinas, smartplus_mac, org_id, maquina_nombre)
        _revisar_vinculo(repo_devs, repo_maquinas, maq, automate_id)
        if not dry_run:
            # Filas espejo: anclas de FK para devices.facility_id / users.organization_id
            if db.query(OrganizationModel).filter(OrganizationModel.id == org_id).first() is None:
                db.add(OrganizationModel(id=org_id))  # la identidad (nombre, CUIT) vive en el YAML
            if db.query(FacilityModel).filter(FacilityModel.id == planta_id).first() is None:
                db.add(FacilityModel(id=planta_id, organization_id=org_id, name=planta.nombre))
            db.commit()

        # 3. Dispositivo Smart Plus
        sp_mac_norm = _normalizar_mac(smartplus_mac)
        sp_vo = MacAddress(sp_mac_norm)
        sp_dev = repo_devs.obtener_por_uid(sp_vo)
        if sp_dev:
            print(f"[=] Dispositivo Smart Plus ya existe: MAC {sp_mac_norm}")
            sp_dev_id = sp_dev.id
            _asignar_planta_si_falta(use_case_devs, sp_dev, planta_id, dry_run)
        else:
            if dry_run:
                print(f"[DRY] Crearía Smart Plus MAC {sp_mac_norm}")
                sp_dev_id = "DRY-SP-DEV-ID"
            else:
                sp_dto = DispositivoCreateDTO(
                    device_uid=sp_mac_norm,
                    nombre=f"SmartPlus-{sp_mac_norm[-4:]}",
                    modelo="SmartPlus",
                    planta_id=planta_id,
                )
                sp_creado = use_case_devs.registrar_dispositivo(sp_dto)
                sp_dev_id = sp_creado.id
                print(f"[+] Smart Plus registrado: MAC {sp_mac_norm} ({sp_dev_id})")

        # 4. Dispositivo Automate 24V-4M
        aut_mac_norm = _normalizar_mac(automate_id)
        aut_vo = MacAddress(aut_mac_norm)
        aut_dev = repo_devs.obtener_por_uid(aut_vo)
        if aut_dev:
            print(f"[=] Dispositivo Automate ya existe: ID {aut_mac_norm}")
            aut_dev_id = aut_dev.id
            _asignar_planta_si_falta(use_case_devs, aut_dev, planta_id, dry_run)
        else:
            if dry_run:
                print(f"[DRY] Crearía Automate ID {aut_mac_norm}")
                aut_dev_id = "DRY-AUT-DEV-ID"
            else:
                aut_dto = DispositivoCreateDTO(
                    device_uid=aut_mac_norm,
                    nombre=f"Automate-{aut_mac_norm[-4:]}",
                    modelo="Automate24V4M",
                    planta_id=planta_id,
                )
                aut_creado = use_case_devs.registrar_dispositivo(aut_dto)
                aut_dev_id = aut_creado.id
                print(f"[+] Automate registrado: ID {aut_mac_norm} ({aut_dev_id})")

        # 5. Máquina o línea (asociada al Smart Plus)
        umbral_w = UMBRAL_MARCHA_W_POR_DEFECTO if umbral_marcha_w is None else umbral_marcha_w
        if maq:
            _ajustar_umbral(use_case_maquinas, maq, umbral_marcha_w, dry_run)
        elif dry_run:
            print(f"[DRY] Crearía Máquina '{maquina_nombre}' con umbral de marcha {umbral_w:g} W")
        else:
            maq_dto = MaquinaCreateDTO(nombre=maquina_nombre, dispositivo_id=sp_dev_id)
            nueva_maq = use_case_maquinas.registrar_maquina(maq_dto, organizacion_id=org_id)
            # El umbral no va en el DTO de alta: se aplica con la actualización.
            use_case_maquinas.actualizar_maquina(
                nueva_maq.id, MaquinaUpdateDTO.model_validate({"umbral_marcha_w": umbral_w})
            )
            print(
                f"[+] Máquina creada: '{maquina_nombre}' ({nueva_maq.id}) vinculada a Smart Plus {sp_mac_norm}, "
                f"umbral de marcha {umbral_w:g} W"
            )

        # 6. Automate que cuenta la producción de la máquina
        _vincular_automate(
            VincularAutomateMaquinaUseCase(repo_maquinas, repo_devs),
            repo_maquinas.obtener_por_dispositivo_id(sp_dev_id),
            aut_dev_id,
            unidad,
            dry_run,
        )

        print("[OK] Alta y aprovisionamiento de planta y máquina completados con éxito.")

    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Alta rápida de planta, SmartPlus, Automate y máquina o línea")
    parser.add_argument("--smartplus-mac", required=True, help="MAC address del Smart Plus (ej: AABBCCDDEEFF)")
    parser.add_argument("--automate-id", required=True, help="ID/MAC address del Automate 24V-4M (ej: 112233445566)")
    parser.add_argument("--org", default="Cliente Confecciones", help="Nombre de la Organización")
    parser.add_argument("--planta", default="Planta Principal", help="Nombre de la Planta")
    parser.add_argument("--maquina", default=MAQUINA_POR_DEFECTO, help="Nombre de la máquina o línea que se mide")
    parser.add_argument(
        "--umbral-marcha-w",
        type=float,
        help=f"Potencia desde la que se considera en marcha. Alta nueva: {UMBRAL_MARCHA_W_POR_DEFECTO:g} W",
    )
    parser.add_argument("--unidad", help="Qué cuenta el Automate en esta máquina (ej: bolsas). Sin valor por defecto")
    parser.add_argument("--dry-run", action="store_true", help="Simular sin escribir en la base de datos")

    args = parser.parse_args()
    provisionar_planta_y_maquina(
        smartplus_mac=args.smartplus_mac,
        automate_id=args.automate_id,
        org_nombre=args.org,
        planta_nombre=args.planta,
        maquina_nombre=args.maquina,
        dry_run=args.dry_run,
        umbral_marcha_w=args.umbral_marcha_w,
        unidad=args.unidad,
    )


if __name__ == "__main__":
    main()
