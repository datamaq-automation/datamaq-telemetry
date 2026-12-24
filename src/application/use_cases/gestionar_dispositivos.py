"""src/application/use_cases/gestionar_dispositivos.py."""

import uuid

import structlog

from src.application.dtos.dispositivo_dto import (
    DispositivoCreateDTO,
    DispositivoResponseDTO,
    DispositivoUpdateDTO,
)
from src.application.dtos.organizacion_dto import (
    OrganizacionResponseDTO,
    PlantaResponseDTO,
)
from src.application.mappers.dispositivo_mapper import (
    DispositivoMapper,
    OrganizacionMapper,
)
from src.domain.telemetria.entities import Dispositivo, Suscripcion
from src.domain.telemetria.exceptions import (
    DispositivoNoEncontradoError,
    LimiteDispositivosExcedidoError,
    PlantaNoEncontradaError,
)
from src.domain.telemetria.ports import (
    RepositorioDispositivosPort,
    RepositorioOrganizacionesPort,
    RepositorioPlanesPort,
    RepositorioSuscripcionesPort,
)
from src.domain.telemetria.servicios.calibracion_medidor import (
    LectorCalibracionPort,
    campos_que_cambian,
    exigir_permiso_de_calibracion,
    normalizar_tipo_instalacion,
)
from src.domain.telemetria.servicios.datos_maestros_medidor import DatosMaestrosMedidorService
from src.domain.telemetria.servicios.identificador_medidor import parsear_identificador_medidor

_logger = structlog.get_logger(__name__)


class GestionarDispositivosUseCase:
    def __init__(
        self,
        repo_dispositivos: RepositorioDispositivosPort,
        repo_organizaciones: RepositorioOrganizacionesPort,
        repo_planes: RepositorioPlanesPort | None = None,
        repo_suscripciones: RepositorioSuscripcionesPort | None = None,
        lector_calibracion: LectorCalibracionPort | None = None,
    ) -> None:
        self.repo_dispositivos = repo_dispositivos
        self.repo_organizaciones = repo_organizaciones
        self.repo_planes = repo_planes
        self.repo_suscripciones = repo_suscripciones
        self.lector_calibracion = lector_calibracion

    def _suscripcion_de(self, organizacion_id: str) -> Suscripcion:
        sus = self.repo_suscripciones.obtener_por_organizacion(organizacion_id) if self.repo_suscripciones else None
        return sus or Suscripcion.por_defecto(organizacion_id)

    def _validar_cupo_dispositivos(self, planta_id: str) -> None:
        planta = self.repo_organizaciones.obtener_planta_por_id(planta_id)
        if not planta:
            return
        org = self.repo_organizaciones.obtener_por_id(planta.organizacion_id)
        if not org:
            return
        # Cooperativas no tienen límite de dispositivos
        if org.es_cooperativa:
            return
        if not self.repo_planes:
            return
        plan_id = self._suscripcion_de(org.id).plan_id
        plan = self.repo_planes.obtener_por_id(plan_id) if plan_id else None
        max_permitido = plan.max_dispositivos if plan else 1
        actual = self.repo_dispositivos.contar_por_organizacion(org.id)
        if actual >= max_permitido:
            raise LimiteDispositivosExcedidoError(
                f"La organización '{org.nombre}' alcanzó el límite de {max_permitido} dispositivos permitidos por su plan."
            )

    def _con_calibracion(self, dispositivos: list[Dispositivo]) -> list[Dispositivo]:
        """Copias para mostrar o comparar, nunca para guardar."""
        if self.lector_calibracion is None or not dispositivos:
            return dispositivos
        guardadas = self.lector_calibracion.leer([d.id for d in dispositivos])
        return [guardadas[d.id].aplicar(d) if d.id in guardadas else d for d in dispositivos]

    def _enriquecer_dispositivo(self, dev: Dispositivo) -> DispositivoResponseDTO:
        return self._a_respuesta(self._con_calibracion([dev])[0])

    def _a_respuesta(self, dev: Dispositivo) -> DispositivoResponseDTO:
        area_id = None
        nodo_unifilar_id = None
        if dev.planta_id and self.repo_organizaciones:
            try:
                disps_layout = self.repo_organizaciones.obtener_dispositivos_layout(dev.planta_id)
                d_layout = next(
                    (d for d in disps_layout if d.device_id in (dev.id, dev.device_uid.valor)),
                    None,
                )
                if d_layout:
                    area_id = d_layout.zona_id
            except Exception as exc:
                _logger.warning("enriquecer_dispositivo_layout_fallo", dispositivo_id=dev.id, error=str(exc))

            try:
                nodos = self.repo_organizaciones.obtener_nodos_unifilar(dev.planta_id)
                nodo = next(
                    (n for n in nodos if n.device_id in (dev.id, dev.device_uid.valor)),
                    None,
                )
                if nodo:
                    nodo_unifilar_id = nodo.id
            except Exception as exc:
                _logger.warning("enriquecer_dispositivo_unifilar_fallo", dispositivo_id=dev.id, error=str(exc))

        return DispositivoMapper.to_dto(dev, area_id=area_id, nodo_unifilar_id=nodo_unifilar_id)

    def listar_dispositivos(
        self, planta_id: str | None = None, organizacion_id: str | None = None
    ) -> list[DispositivoResponseDTO]:
        dispositivos = self.repo_dispositivos.listar(planta_id, organizacion_id=organizacion_id)
        return [self._a_respuesta(d) for d in self._con_calibracion(dispositivos)]

    def obtener_dispositivo(self, id_o_uid: str) -> DispositivoResponseDTO:
        dev = self.repo_dispositivos.obtener_por_id(id_o_uid)
        if not dev:
            try:
                ident = parsear_identificador_medidor(id_o_uid)
            except ValueError:
                ident = None
            if ident is not None:
                dev = self.repo_dispositivos.obtener_por_uid(ident.mac, ident.medidor_id)
        if not dev:
            raise DispositivoNoEncontradoError(f"Dispositivo '{id_o_uid}' no encontrado.")
        return self._enriquecer_dispositivo(dev)

    def obtener_dispositivo_de_organizacion(self, id_o_uid: str, organizacion_id: str | None) -> DispositivoResponseDTO:
        """Como `obtener_dispositivo`, pero solo si el dispositivo está en la organización (misma regla que el listado).

        Si es de otra organización, o no hay organización en el claim, responde como inexistente: no revela que existe.
        La búsqueda por id y por UID pasan por la misma comprobación.
        """
        dispositivo = self.obtener_dispositivo(id_o_uid)
        if organizacion_id is None or not any(
            d.id == dispositivo.id for d in self.repo_dispositivos.listar(None, organizacion_id=organizacion_id)
        ):
            raise DispositivoNoEncontradoError(f"Dispositivo '{id_o_uid}' no encontrado.")
        return dispositivo

    def registrar_dispositivo(self, dto: DispositivoCreateDTO, puede_calibrar: bool = False) -> DispositivoResponseDTO:
        nuevo_id = str(uuid.uuid4())
        if not puede_calibrar:
            # Se compara con un alta sin calibración: mandar el valor inicial no es calibrar (#328).
            sin_calibrar = DispositivoMapper.create_dto_to_entity(
                DispositivoCreateDTO(device_uid=dto.device_uid), nuevo_id
            )
            exigir_permiso_de_calibracion(campos_que_cambian(sin_calibrar, dto.model_dump()), puede_calibrar)
        if dto.planta_id:
            self._validar_cupo_dispositivos(dto.planta_id)
        entity = DispositivoMapper.create_dto_to_entity(dto, nuevo_id)
        saved = self.repo_dispositivos.guardar(entity)
        return self._enriquecer_dispositivo(saved)

    def actualizar_dispositivo_de_organizacion(
        self,
        id_o_uid: str,
        dto: DispositivoUpdateDTO,
        organizacion_id: str | None,
        es_superadmin: bool = False,
    ) -> DispositivoResponseDTO:
        """Actualiza solo si el dispositivo es de la organización de quien llama (datamaq#118).

        Un dispositivo ajeno responde como inexistente, igual que la lectura. La planta de destino tiene que
        pertenecer a la misma organización. El superadmin no tiene filtro.
        """
        if not es_superadmin:
            self.obtener_dispositivo_de_organizacion(id_o_uid, organizacion_id)
            if dto.planta_id is not None:
                planta = self.repo_organizaciones.obtener_planta_por_id(dto.planta_id)
                if planta is None or planta.organizacion_id != organizacion_id:
                    raise PlantaNoEncontradaError(f"Planta {dto.planta_id} no encontrada.")
        return self.actualizar_dispositivo(id_o_uid, dto, puede_calibrar=es_superadmin)

    def actualizar_dispositivo(
        self, id_o_uid: str, dto: DispositivoUpdateDTO, puede_calibrar: bool = False
    ) -> DispositivoResponseDTO:
        dev = self.repo_dispositivos.obtener_por_id(id_o_uid)
        if not dev:
            try:
                ident = parsear_identificador_medidor(id_o_uid)
            except ValueError:
                ident = None
            if ident is not None:
                dev = self.repo_dispositivos.obtener_por_uid(ident.mac, ident.medidor_id)
        if not dev:
            raise DispositivoNoEncontradoError(f"Dispositivo '{id_o_uid}' no encontrado.")

        valores = dto.model_dump()
        cambian = campos_que_cambian(self._con_calibracion([dev])[0], valores)
        # Primero el permiso: un cliente recibe siempre 403, esté o no el campo en el YAML.
        exigir_permiso_de_calibracion(cambian, puede_calibrar)
        self._rechazar_campos_gobernados_por_yaml(dev, cambian)
        if "tipo_instalacion" in cambian:
            valores["tipo_instalacion"] = normalizar_tipo_instalacion(valores["tipo_instalacion"])
        if dto.planta_id is not None and "planta_id" in cambian:
            self._validar_cupo_dispositivos(dto.planta_id)
        for campo in cambian:
            setattr(dev, campo, valores[campo])

        saved = self.repo_dispositivos.guardar(dev)
        # Alcanza a las cachés de este proceso: la API y el listener MQTT lo comparten (uvicorn con un solo worker).
        try:
            from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
            from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta

            ResolvedorDispositivoIngesta.invalidar_equipo(saved.device_uid)
            IngestarAutomateUseCase.invalidar_equipo(saved.device_uid.valor)
        except Exception as exc:
            _logger.warning("invalidar_cache_dispositivo_fallo", device_uid=saved.device_uid.valor, error=str(exc))
        return self._enriquecer_dispositivo(saved)

    def _rechazar_campos_gobernados_por_yaml(self, dev: Dispositivo, cambian: set[str]) -> None:
        """Un campo declarado en el YAML para este medidor no se cambia por API (422), nunca un no-op silencioso."""
        instalacion = self.repo_organizaciones.obtener_instalacion_medidor(dev.id)
        nodos = self.repo_organizaciones.obtener_nodos_unifilar(dev.planta_id) if dev.planta_id else []
        gobernados = DatosMaestrosMedidorService.campos_gobernados_por_yaml(dev.id, instalacion, nodos)
        if not gobernados:
            return
        DatosMaestrosMedidorService.rechazar_escritura_de_campos_gobernados(cambian, gobernados)

    def listar_organizaciones(self) -> list[OrganizacionResponseDTO]:
        orgs = self.repo_organizaciones.listar_organizaciones()
        return [OrganizacionMapper.org_to_dto(o, self._suscripcion_de(o.id)) for o in orgs]

    def listar_plantas(self, organizacion_id: str | None = None) -> list[PlantaResponseDTO]:
        plantas = self.repo_organizaciones.listar_plantas(organizacion_id)
        return [OrganizacionMapper.planta_to_dto(p) for p in plantas]
