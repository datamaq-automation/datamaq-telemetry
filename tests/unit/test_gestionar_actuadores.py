"""tests/unit/test_gestionar_actuadores.py."""

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.application.dtos.actuador_dto import (
    ActuadorCreateDTO,
    ActuadorUpdateDTO,
    ComandoActuadorDTO,
)
from src.application.use_cases.gestionar_actuadores import GestionarActuadoresUseCase
from src.application.use_cases.monitorear_potencia_y_alarma import (
    MonitorearPotenciaYAlarmaUseCase,
)
from src.domain.notificaciones.entities import (
    ActuadorIoT,
    EstadoActuador,
)
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.infrastructure.sqlalchemy.models import Base
from src.infrastructure.sqlalchemy.repositories.actuadores_repository import (
    SQLAlchemyActuadoresRepository,
)


class TestGestionarActuadoresUseCase:
    """Tests unitarios para la administración de actuadores IoT."""

    def test_crear_actuador_exitoso(self) -> None:
        repo_actuadores = MagicMock()
        repo_org = MagicMock()
        publicador = MagicMock()

        planta = MagicMock()
        planta.id = "planta-demo"
        repo_org.obtener_planta_por_id.return_value = planta

        dto = ActuadorCreateDTO(
            nombre="Sirena Principal",
            planta_id="planta-demo",
            tuya_device_id="eb9195f0784612c29cy6dd",
            local_key="?f6AW->WF<86YA;`",
            ip_lan="192.168.1.16",
            tipo="SIRENA_BALIZA",
            alerta_asignada="EXCESO_POTENCIA_CONTRATADA",
        )

        def mock_guardar(actuador: ActuadorIoT) -> ActuadorIoT:
            return actuador

        repo_actuadores.guardar.side_effect = mock_guardar

        use_case = GestionarActuadoresUseCase(repo_actuadores, repo_org, publicador)
        resultado = use_case.crear(dto, organizacion_id="org-demo")

        assert resultado.nombre == "Sirena Principal"
        assert resultado.planta_id == "planta-demo"
        assert resultado.organizacion_id == "org-demo"
        assert resultado.tuya_device_id == "eb9195f0784612c29cy6dd"
        assert resultado.alerta_asignada == "EXCESO_POTENCIA_CONTRATADA"
        assert repo_actuadores.guardar.called

    def test_crear_actuador_planta_inexistente_lanza_error(self) -> None:
        repo_actuadores = MagicMock()
        repo_org = MagicMock()
        publicador = MagicMock()

        repo_org.obtener_planta_por_id.return_value = None

        dto = ActuadorCreateDTO(
            nombre="Sirena",
            planta_id="planta-falsa",
            tuya_device_id="dev123456",
            local_key="key12345678",
        )

        use_case = GestionarActuadoresUseCase(repo_actuadores, repo_org, publicador)

        with pytest.raises(PlantaNoEncontradaError):
            use_case.crear(dto, organizacion_id="org-demo")

    def test_listar_actuadores_por_planta(self) -> None:
        repo_actuadores = MagicMock()
        repo_org = MagicMock()
        publicador = MagicMock()

        actuador = ActuadorIoT(
            id="act-1",
            planta_id="planta-demo",
            organizacion_id="org-demo",
            nombre="Rele 1",
            tuya_device_id="dev1",
            local_key="key12345678",
        )
        repo_actuadores.listar_por_planta.return_value = [actuador]

        use_case = GestionarActuadoresUseCase(repo_actuadores, repo_org, publicador)
        lista = use_case.listar(planta_id="planta-demo")

        assert len(lista) == 1
        assert lista[0].id == "act-1"
        assert lista[0].nombre == "Rele 1"

    def test_actualizar_actuador(self) -> None:
        repo_actuadores = MagicMock()
        repo_org = MagicMock()
        publicador = MagicMock()

        actuador = ActuadorIoT(
            id="act-1",
            planta_id="planta-demo",
            organizacion_id="org-demo",
            nombre="Rele 1",
            tuya_device_id="dev1",
            local_key="key12345678",
        )
        repo_actuadores.obtener_por_id.return_value = actuador
        repo_actuadores.guardar.side_effect = lambda a: a

        use_case = GestionarActuadoresUseCase(repo_actuadores, repo_org, publicador)
        actualizado = use_case.actualizar("act-1", ActuadorUpdateDTO(nombre="Rele Actualizado", esta_activo=False))

        assert actualizado.nombre == "Rele Actualizado"
        assert actualizado.esta_activo is False

    @pytest.mark.asyncio
    async def test_conmutar_actuador_manual(self) -> None:
        repo_actuadores = MagicMock()
        repo_org = MagicMock()
        publicador = AsyncMock()
        publicador.publicar_comando_actuador.return_value = True

        actuador = ActuadorIoT(
            id="act-1",
            planta_id="planta-demo",
            organizacion_id="org-demo",
            nombre="Rele 1",
            tuya_device_id="dev1",
            local_key="key12345678",
            estado=EstadoActuador.OFF,
        )
        repo_actuadores.obtener_por_id.return_value = actuador
        repo_actuadores.guardar.side_effect = lambda a: a

        use_case = GestionarActuadoresUseCase(repo_actuadores, repo_org, publicador)
        exito = await use_case.conmutar("act-1", ComandoActuadorDTO(accion="ACTIVAR"))

        assert exito is True
        assert actuador.estado == EstadoActuador.ON
        assert publicador.publicar_comando_actuador.called


class TestIntegracionAlarmaMultiActuador:
    """Verifica que el monitor de potencia dispare a los actuadores específicos de la planta."""

    @pytest.mark.asyncio
    async def test_disparo_notifica_actuadores_asignados_a_la_planta(self) -> None:
        repo_org = MagicMock()
        planta = MagicMock()
        repo_org.obtener_planta_por_id.return_value = planta
        repo_org.obtener_nodos_unifilar.return_value = []

        factura = MagicMock()
        factura.tipo_dato = "potencia"
        factura.potencia_contratada_punta_kw = 100.0  # 100 kW = 100,000 W
        factura.potencia_contratada_fuera_punta_kw = None
        repo_org.obtener_facturas_planta.return_value = [factura]

        buffer = MagicMock()
        publisher = AsyncMock()
        publisher.publicar_comando_actuador.return_value = True
        repo_telem = MagicMock()
        repo_actuadores = MagicMock()

        actuador_planta = ActuadorIoT(
            id="act-planta-demo",
            planta_id="planta-demo",
            organizacion_id="org-demo",
            nombre="Sirena TGBT",
            tuya_device_id="tuya-tgbt-1",
            local_key="key12345678",
            alerta_asignada="EXCESO_POTENCIA_CONTRATADA",
        )
        repo_actuadores.listar_por_alerta.return_value = [actuador_planta]

        use_case = MonitorearPotenciaYAlarmaUseCase(
            repo_organizaciones=repo_org,
            buffer_telemetria=buffer,
            publisher=publisher,
            repo_telemetria=repo_telem,
            repo_actuadores=repo_actuadores,
            evaluar_cualquier_minuto=True,
        )
        # Simular lectura instantánea de 115 kW (> 100 kW contratados)
        use_case._obtener_potencia_adquirida_viva = MagicMock(return_value=115000.0)

        # Resetear estado de planta
        MonitorearPotenciaYAlarmaUseCase._estados_alarma_planta["planta-demo"] = False

        resultado = await use_case.ejecutar("planta-demo")

        assert resultado.alarma_activa is True
        assert resultado.porcentaje_uso == 115.0
        assert repo_actuadores.listar_por_alerta.called
        assert publisher.publicar_comando_actuador.called
        # Verificar argumentos del comando
        llamada = publisher.publicar_comando_actuador.call_args
        assert llamada.kwargs["actuador"] == actuador_planta
        assert llamada.kwargs["accion"] == "ACTIVAR"

    @pytest.mark.asyncio
    async def test_apagar_manual_no_reenciende_hasta_siguiente_bloque(self) -> None:
        repo_org = MagicMock()
        planta = MagicMock()
        repo_org.obtener_planta_por_id.return_value = planta
        repo_org.obtener_nodos_unifilar.return_value = []

        factura = MagicMock()
        factura.tipo_dato = "potencia"
        factura.potencia_contratada_punta_kw = 100.0  # 100 kW = 100,000 W
        factura.potencia_contratada_fuera_punta_kw = None
        repo_org.obtener_facturas_planta.return_value = [factura]

        buffer = MagicMock()
        publisher = AsyncMock()
        publisher.publicar_comando_actuador.return_value = True
        repo_telem = MagicMock()
        repo_actuadores = MagicMock()

        actuador_planta = ActuadorIoT(
            id="act-planta-demo",
            planta_id="planta-demo",
            organizacion_id="org-demo",
            nombre="Sirena TGBT",
            tuya_device_id="tuya-tgbt-1",
            local_key="key12345678",
            alerta_asignada="EXCESO_POTENCIA_CONTRATADA",
        )
        repo_actuadores.listar_por_alerta.return_value = [actuador_planta]

        use_case = MonitorearPotenciaYAlarmaUseCase(
            repo_organizaciones=repo_org,
            buffer_telemetria=buffer,
            publisher=publisher,
            repo_telemetria=repo_telem,
            repo_actuadores=repo_actuadores,
            evaluar_cualquier_minuto=True,
        )
        use_case._obtener_potencia_adquirida_viva = MagicMock(return_value=115000.0)

        MonitorearPotenciaYAlarmaUseCase._estados_alarma_planta["planta-demo"] = False

        # 1. Primer ciclo del bloque: dispara la alarma y activa el actuador
        res1 = await use_case.ejecutar("planta-demo")
        assert res1.alarma_activa is True
        assert publisher.publicar_comando_actuador.call_count == 1
        assert actuador_planta.estado == EstadoActuador.ON

        # 2. Usuario apaga manualmente el actuador desde la UI o botón físico
        actuador_planta.estado = EstadoActuador.OFF

        # 3. Siguiente ciclo de monitoreo en el mismo bloque: NO debe volver a encenderlo
        res2 = await use_case.ejecutar("planta-demo")
        assert res2.alarma_activa is True
        assert publisher.publicar_comando_actuador.call_count == 1
        assert actuador_planta.estado == EstadoActuador.OFF


class TestActuadoresRepositoryYRouter:
    """Pruebas unitarias con SQLite en memoria para SQLAlchemyActuadoresRepository."""

    @pytest.fixture()
    def repo(self) -> Iterator[SQLAlchemyActuadoresRepository]:
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)()
        try:
            yield SQLAlchemyActuadoresRepository(session)
        finally:
            session.close()
            engine.dispose()

    def test_guardar_y_obtener_por_id(self, repo: SQLAlchemyActuadoresRepository) -> None:
        act = ActuadorIoT(
            id="act-1", planta_id="pl-1", organizacion_id="org-1", nombre="Sirena", tuya_device_id="d1", local_key="k1"
        )
        assert repo.guardar(act).id == "act-1"
        recuperado = repo.obtener_por_id("act-1")
        assert recuperado is not None and recuperado.nombre == "Sirena"

        act.nombre = "Sirena Modificada"
        act.estado = EstadoActuador.ON
        repo.guardar(act)
        actualizado = repo.obtener_por_id("act-1")
        assert actualizado is not None and actualizado.estado == EstadoActuador.ON

    def test_listar_por_planta_y_alerta(self, repo: SQLAlchemyActuadoresRepository) -> None:
        act1 = ActuadorIoT(
            id="a1",
            planta_id="pl-1",
            organizacion_id="org-1",
            nombre="Activo",
            tuya_device_id="d1",
            local_key="k1",
            alerta_asignada="EXCESO",
            esta_activo=True,
        )
        act2 = ActuadorIoT(
            id="a2",
            planta_id="pl-1",
            organizacion_id="org-1",
            nombre="Inactivo",
            tuya_device_id="d2",
            local_key="k2",
            alerta_asignada="EXCESO",
            esta_activo=False,
        )
        repo.guardar(act1)
        repo.guardar(act2)

        assert len(repo.listar_por_planta("pl-1", solo_activos=True)) == 1
        assert len(repo.listar_por_planta("pl-1", solo_activos=False)) == 2
        assert len(repo.listar_por_alerta("pl-1", "EXCESO")) == 1
        assert len(repo.listar_por_alerta("pl-1", "OTRA")) == 0

    def test_eliminar(self, repo: SQLAlchemyActuadoresRepository) -> None:
        act = ActuadorIoT(
            id="a3", planta_id="pl-1", organizacion_id="org-1", nombre="Relé", tuya_device_id="d3", local_key="k3"
        )
        repo.guardar(act)
        assert repo.eliminar("a3") is True
        assert repo.obtener_por_id("a3") is None
        assert repo.eliminar("inexistente") is False
