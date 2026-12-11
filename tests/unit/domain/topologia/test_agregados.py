"""tests/unit/domain/topologia/test_agregados.py — Pruebas unitarias de Agregados y Raíces de Agregado."""

import pytest

from src.domain.topologia.entities import (
    ActivoUnifilar,
    Organizacion,
    Planta,
    ZonaPlanta,
)
from src.domain.topologia.exceptions import (
    DispositivoLayoutNoEncontradoError,
    InvariantePlantaError,
    JerarquiaCiclicaError,
    ZonaNoEncontradaError,
)
from src.domain.topologia.value_objects import (
    CUIT,
    CoordenadasPlano2D,
    DimensionPlano2D,
    EmailContacto,
    TensionNominal,
    TipoActivoElectrico,
)


class TestOrganizacionAggregate:
    """Pruebas del agregado Organizacion."""

    def test_creacion_exitosa(self):
        cuit = CUIT("30-00000015-5")
        email = EmailContacto("admin@cliente-alfa.example")
        org = Organizacion(
            id="org_1",
            nombre="Cristal Avellaneda",
            cuit=cuit,
            email_contacto=email,
            telefono_contacto="+54 11 4200-0000",
            es_cooperativa=True,
        )
        assert org.id == "org_1"
        assert org.nombre == "Cristal Avellaneda"
        assert org.cuit == cuit
        assert org.es_cooperativa is True

    def test_nombre_vacio_falla(self):
        with pytest.raises(InvariantePlantaError, match="El nombre de la organización no puede estar vacío"):
            Organizacion(id="org_2", nombre="   ")

    def test_actualizar_datos_contacto(self):
        org = Organizacion(id="org_1", nombre="Org Test")
        assert org.cuit is None
        nuevo_cuit = CUIT("20123456786")
        org.actualizar_datos_contacto(cuit=nuevo_cuit, telefono="  011 1234-5678  ")
        assert org.cuit == nuevo_cuit
        assert org.telefono_contacto == "011 1234-5678"


class TestPlantaAggregate:
    """Pruebas de la Raíz de Agregado Planta y sus entidades hijas (Zonas, Layout)."""

    def test_slug_automatico(self):
        planta = Planta(id="p1", organizacion_id="org1", nombre="Planta San Martín - Hornos")
        assert planta.slug == "planta-san-martin-hornos"

    def test_slug_manual(self):
        planta = Planta(id="p1", organizacion_id="org1", nombre="Planta A", slug="custom-slug")
        assert planta.slug == "custom-slug"

    def test_nombre_planta_vacio_falla(self):
        with pytest.raises(InvariantePlantaError, match="El nombre de la planta no puede estar vacío"):
            Planta(id="p1", organizacion_id="org1", nombre="")

    def test_agregar_y_consultar_zonas(self):
        planta = Planta(id="p1", organizacion_id="org1", nombre="Planta Principal")
        zona = ZonaPlanta(
            id="z_horno",
            nombre="Sector Hornos",
            posicion=CoordenadasPlano2D(10.0, 10.0),
            dimension=DimensionPlano2D(30.0, 40.0),
        )
        planta.agregar_zona(zona)
        assert len(planta.zonas) == 1
        assert planta.zonas[0].id == "z_horno"

    def test_posicionar_dispositivo_en_zona(self):
        planta = Planta(id="p1", organizacion_id="org1", nombre="Planta Principal")
        zona = ZonaPlanta(
            id="z_nave1",
            nombre="Nave 1",
            posicion=CoordenadasPlano2D(0.0, 0.0),
            dimension=DimensionPlano2D(50.0, 50.0),
        )
        planta.agregar_zona(zona)

        planta.posicionar_dispositivo(
            device_id="med_01",
            posicion=CoordenadasPlano2D(25.0, 25.0),
            zona_id="z_nave1",
        )

        assert len(planta.dispositivos_layout) == 1
        layout = planta.dispositivos_layout[0]
        assert layout.device_id == "med_01"
        assert layout.zona_id == "z_nave1"
        assert layout.posicion.x == 25.0

    def test_posicionar_en_zona_inexistente_falla(self):
        planta = Planta(id="p1", organizacion_id="org1", nombre="Planta Principal")
        with pytest.raises(ZonaNoEncontradaError, match="no existe en la planta"):
            planta.posicionar_dispositivo(
                device_id="med_01",
                posicion=CoordenadasPlano2D(10.0, 10.0),
                zona_id="zona_fantasma",
            )

    def test_eliminar_zona_desvincula_dispositivos(self):
        planta = Planta(id="p1", organizacion_id="org1", nombre="Planta Principal")
        zona = ZonaPlanta(
            id="z_corte",
            nombre="Sector Corte",
            posicion=CoordenadasPlano2D(0.0, 0.0),
            dimension=DimensionPlano2D(20.0, 20.0),
        )
        planta.agregar_zona(zona)
        planta.posicionar_dispositivo("med_corte", CoordenadasPlano2D(5.0, 5.0), zona_id="z_corte")

        # Al eliminar la zona, el dispositivo no se borra, pero su zona_id pasa a None para mantener consistencia
        planta.eliminar_zona("z_corte")
        assert len(planta.zonas) == 0
        assert len(planta.dispositivos_layout) == 1
        assert planta.dispositivos_layout[0].zona_id is None

    def test_remover_dispositivo_layout(self):
        planta = Planta(id="p1", organizacion_id="org1", nombre="Planta Principal")
        planta.posicionar_dispositivo("med_01", CoordenadasPlano2D(10.0, 20.0))
        assert len(planta.dispositivos_layout) == 1

        planta.remover_dispositivo_layout("med_01")
        assert len(planta.dispositivos_layout) == 0

        with pytest.raises(DispositivoLayoutNoEncontradoError):
            planta.remover_dispositivo_layout("med_01")


class TestActivoUnifilarHierarchy:
    """Pruebas de la jerarquía eléctrica acíclica (DAG)."""

    def test_creacion_activo_valido(self):
        activo = ActivoUnifilar(
            id="trafo_1",
            planta_id="p1",
            nombre="Transformador Principal 1",
            tipo=TipoActivoElectrico.TRANSFORMADOR,
            tension_nominal=TensionNominal(13200.0),
            capacidad_nominal_kva=1250.0,
        )
        assert activo.id == "trafo_1"
        assert activo.tension_nominal.es_media_tension is True

    def test_vincular_padre_directo_sin_ciclo(self):
        tgbt = ActivoUnifilar(
            id="tgbt_1",
            planta_id="p1",
            nombre="TGBT 1",
            tipo=TipoActivoElectrico.TGBT,
            tension_nominal=TensionNominal(380.0),
        )
        grafo = {"trafo_1": None}
        tgbt.vincular_padre("trafo_1", grafo)
        assert tgbt.parent_id == "trafo_1"

    def test_vincular_a_si_mismo_falla(self):
        nodo = ActivoUnifilar(
            id="n1",
            planta_id="p1",
            nombre="Nodo 1",
            tipo=TipoActivoElectrico.TGBT,
            tension_nominal=TensionNominal(380.0),
        )
        with pytest.raises(JerarquiaCiclicaError, match="no puede ser su propio padre"):
            nodo.vincular_padre("n1", {})

    def test_vincular_ciclo_indirecto_falla(self):
        # Acometida -> Trafo -> TGBT -> Seccional
        # Intentar que Trafo tenga como padre a Seccional crearía un ciclo: Trafo -> TGBT -> Seccional -> Trafo
        grafo = {
            "tgbt_1": "trafo_1",
            "seccional_1": "tgbt_1",
        }
        trafo = ActivoUnifilar(
            id="trafo_1",
            planta_id="p1",
            nombre="Trafo 1",
            tipo=TipoActivoElectrico.TRANSFORMADOR,
            tension_nominal=TensionNominal(13200.0),
        )
        with pytest.raises(JerarquiaCiclicaError, match="Detección de ciclo en la jerarquía eléctrica"):
            trafo.vincular_padre("seccional_1", grafo)
