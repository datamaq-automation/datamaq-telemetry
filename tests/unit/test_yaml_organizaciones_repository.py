# tests/unit/test_yaml_organizaciones_repository.py
from src.domain.telemetria.value_objects import TipoNodoUnifilar
from src.infrastructure.yaml.repositories.organizaciones_repository import (
    YamlOrganizacionesRepository,
)


def test_yaml_organizaciones_repository(tmp_path):
    subfolder = tmp_path / "organizaciones"
    subfolder.mkdir()
    yaml_file = subfolder / "test_org.yml"
    yaml_file.write_text(
        """
organizaciones:
  - id: "org-test-1"
    nombre: "Test Org"
    plan_id: "plan-pro"
    cuit: "20-99999999-9"
    email_contacto: "test@org.com"
    telefono_contacto: "123456"
    modo_free: "COMUNIDAD_ABIERTA"
    plantas:
      - id: "planta-test-1"
        nombre: "Planta Test"
        direccion: "Calle Test 123"
        nodos_unifilar:
          - id: "nodo-t1"
            nombre: "Nodo Principal"
            tipo: "TGBT"
        zonas:
          - id: "zona-t1"
            nombre: "Zona A"
            color: "#00FF00"
            coordenadas:
              x: 5.0
              y: 5.0
              ancho: 50.0
              alto: 50.0
        dispositivos_layout:
          - dispositivo_id: "dev-t1"
            zona_id: "zona-t1"
            posicion:
              x: 10.0
              y: 10.0
""",
        encoding="utf-8",
    )

    repo = YamlOrganizacionesRepository(data_dir=str(tmp_path))

    # Test listar y obtener por ID
    orgs = repo.listar_organizaciones()
    assert len(orgs) == 1
    assert orgs[0].id == "org-test-1"
    assert orgs[0].nombre == "Test Org"
    # `modo_free`/`plan_id` del YAML se ignoran: la suscripción vive en MySQL (E2)
    assert not hasattr(orgs[0], "modo_free")
    assert orgs[0].cuit == "20-99999999-9"

    org = repo.obtener_por_id("org-test-1")
    assert org is not None
    assert org.nombre == "Test Org"

    assert repo.obtener_por_id("inexistente") is None

    # Test plantas
    plantas = repo.listar_plantas("org-test-1")
    assert len(plantas) == 1
    assert plantas[0].id == "planta-test-1"

    planta = repo.obtener_planta_por_id("planta-test-1")
    assert planta is not None
    assert planta.nombre == "Planta Test"

    # Test nodos unifilar
    nodos = repo.obtener_nodos_unifilar("planta-test-1")
    assert len(nodos) == 1
    assert nodos[0].id == "nodo-t1"
    assert nodos[0].tipo == TipoNodoUnifilar.TGBT

    # Test zonas
    zonas = repo.obtener_zonas_planta("planta-test-1")
    assert len(zonas) == 1
    assert zonas[0].id == "zona-t1"
    assert zonas[0].coordenadas.ancho_porcentaje == 50.0

    # Test layout dispositivos
    layout = repo.obtener_dispositivos_layout("planta-test-1")
    assert len(layout) == 1
    assert layout[0].device_id == "dev-t1"
    assert layout[0].posicion.x_porcentaje == 10.0


def test_yaml_organizaciones_repository_casos_borde(tmp_path):
    subfolder = tmp_path / "corrupted"
    subfolder.mkdir()

    # Archivo vacío
    file_empty = subfolder / "empty.yml"
    file_empty.write_text("", encoding="utf-8")

    # Archivo inválido
    file_invalid = subfolder / "invalid.yml"
    file_invalid.write_text("::: invalid yaml content :::", encoding="utf-8")

    # Archivo dict sin id
    file_no_id = subfolder / "no_id.yml"
    file_no_id.write_text("foo: bar", encoding="utf-8")

    repo = YamlOrganizacionesRepository(data_dir=str(tmp_path))
    assert repo.listar_organizaciones() == []
    assert repo.obtener_por_id("any") is None
    assert repo.listar_plantas() == []
    assert repo.obtener_planta_por_id("any") is None


def test_obtener_instalacion_medidor_resuelve_por_dispositivo_id_con_id_semantico(tmp_path):
    # Nomenclatura estructurada: el `id` del medidor es un slug `meter-*` y el UUID del
    # dispositivo va en `dispositivo_id`, que es la clave con la que se une a la telemetría.
    (tmp_path / "org.yml").write_text(
        """
organizaciones:
  - id: "org-x"
    nombre: "Org X"
    plantas:
      - id: "planta-x"
        nombre: "Planta X"
        medidores:
          - id: "meter-x-principal-medicion-01"
            dispositivo_id: "11111111-2222-3333-4444-555555555555"
            tag_ubicacion: "TGBT Usina"
            tipo_instalacion: "CONSUMO"
            fases_con_ti: "R,S,T"
""",
        encoding="utf-8",
    )
    repo = YamlOrganizacionesRepository(data_dir=str(tmp_path))

    inst = repo.obtener_instalacion_medidor("11111111-2222-3333-4444-555555555555")
    assert inst is not None
    assert inst.dispositivo_id == "11111111-2222-3333-4444-555555555555"
    assert inst.tag_ubicacion == "TGBT Usina"
    assert inst.fases_con_ti == "R,S,T"
    # El slug sigue resolviendo, como cualquier `id` declarado.
    assert repo.obtener_instalacion_medidor("meter-x-principal-medicion-01") is not None
    assert repo.obtener_instalacion_medidor("99999999-2222-3333-4444-555555555555") is None


def test_yaml_organizaciones_repository_estructura_modular_isa95(tmp_path):
    # Nivel 1 & 2: organizaciones/org-acme/
    org_dir = tmp_path / "organizaciones" / "org-acme"
    org_dir.mkdir(parents=True)
    org_file = org_dir / "organizacion.yml"
    org_file.write_text(
        """
id: "org-acme"
nombre: "Acme Industrial S.A."
plan_id: "plan-pro"
cuit: "30-11223344-5"
email_contacto: "contacto@acme.com"
telefono_contacto: "+541199998888"
modo_free: "PRIVADO_BASICO"
""",
        encoding="utf-8",
    )

    # Nivel 2 & 3: plantas/planta-pacheco/
    planta_dir = org_dir / "plantas" / "planta-pacheco"
    planta_dir.mkdir(parents=True)
    planta_file = planta_dir / "planta.yml"
    planta_file.write_text(
        """
id: "planta-pacheco"
nombre: "Planta Pacheco"
direccion: "Ruta 9 Km 35"
latitud: -34.45
longitud: -58.63
layout_svg_url: "/svg/pacheco.svg"
""",
        encoding="utf-8",
    )

    # Nivel 3: unifilar.yml
    unifilar_file = planta_dir / "unifilar.yml"
    unifilar_file.write_text(
        """
nodos:
  - id: "nodo-trafo"
    nombre: "Transformador 1"
    tipo: "TRANSFORMADOR"
    tension_nominal_v: 13200.0
    capacidad_nominal_kva: 1000.0
  - id: "nodo-horno"
    nombre: "Horno Inducción"
    tipo: "CARGA"
    padre_id: "nodo-trafo"
    dispositivo_id: "dev-horno-1"
    potencia_nominal_kw: 300.0
    uso_significativo: true
    categoria_uso: "PROCESO_PRODUCTIVO"
    variable_relevante: "toneladas_acero"
""",
        encoding="utf-8",
    )

    # Nivel 3: layout.yml
    layout_file = planta_dir / "layout.yml"
    layout_file.write_text(
        """
zonas:
  - id: "zona-forja"
    nombre: "Nave Forja"
    color: "#FF0000"
    coordenadas:
      x: 5.0
      y: 10.0
      ancho: 80.0
      alto: 40.0
dispositivos:
  - dispositivo_id: "dev-horno-1"
    zona_id: "zona-forja"
    posicion:
      x: 15.0
      y: 20.0
""",
        encoding="utf-8",
    )

    repo = YamlOrganizacionesRepository(data_dir=str(tmp_path))

    # Verificar organización
    orgs = repo.listar_organizaciones()
    assert len(orgs) == 1
    assert orgs[0].id == "org-acme"
    assert orgs[0].nombre == "Acme Industrial S.A."

    org = repo.obtener_por_id("org-acme")
    assert org is not None
    assert org.cuit == "30-11223344-5"

    # Verificar planta asociada
    plantas = repo.listar_plantas(organizacion_id="org-acme")
    assert len(plantas) == 1
    assert plantas[0].id == "planta-pacheco"
    assert plantas[0].nombre == "Planta Pacheco"
    assert plantas[0].organizacion_id == "org-acme"

    # Verificar unifilar
    nodos = repo.obtener_nodos_unifilar("planta-pacheco")
    assert len(nodos) == 2
    assert nodos[0].id == "nodo-trafo"
    assert nodos[0].tipo == TipoNodoUnifilar.TRANSFORMADOR
    assert nodos[1].id == "nodo-horno"
    assert nodos[1].uso_significativo is True
    assert nodos[1].potencia_nominal_kw == 300.0
    assert nodos[1].variable_relevante == "toneladas_acero"

    # Verificar zonas y layout
    zonas = repo.obtener_zonas_planta("planta-pacheco")
    assert len(zonas) == 1
    assert zonas[0].id == "zona-forja"

    disp_layout = repo.obtener_dispositivos_layout("planta-pacheco")
    assert len(disp_layout) == 1
    assert disp_layout[0].device_id == "dev-horno-1"
    assert disp_layout[0].posicion.x_porcentaje == 15.0


def test_obtener_instalacion_medidor_los_constituyentes():
    repo = YamlOrganizacionesRepository(data_dir="tests/fixtures/data_sintetica")
    # Debe resolver por UUID
    inst_uuid = repo.obtener_instalacion_medidor("bbbbbbbb-0000-4000-8000-000000000001")
    assert inst_uuid is not None
    assert inst_uuid.correccion_angular_fases == "R:-60,S:60"
    assert inst_uuid.fases_con_ti == "R,S"

    # Debe resolver por alias '364'
    inst_alias = repo.obtener_instalacion_medidor("364")
    assert inst_alias is not None
    assert inst_alias.correccion_angular_fases == "R:-60,S:60"

    # Debe resolver por MAC/device_uid
    inst_mac = repo.obtener_instalacion_medidor("D4:8C:49:F0:35:A8")
    assert inst_mac is not None
    assert inst_mac.correccion_angular_fases == "R:-60,S:60"

    # Trafo 2 (2do medidor): R:-60,S:0 y fases R,S.
    inst_trafo2 = repo.obtener_instalacion_medidor("bbbbbbbb-0000-4000-8000-000000000002")
    assert inst_trafo2 is not None
    assert inst_trafo2.correccion_angular_fases == "R:-60,S:0"
    assert inst_trafo2.fases_con_ti == "R,S"

    inst_trafo2_alias = repo.obtener_instalacion_medidor("369")
    assert inst_trafo2_alias is not None
    assert inst_trafo2_alias.correccion_angular_fases == "R:-60,S:0"


def test_obtener_instalacion_medidor_clientes_industriales_y_hogar():
    repo = YamlOrganizacionesRepository(data_dir="tests/fixtures/data_sintetica")

    # Hogar monofásico
    hogar = repo.obtener_instalacion_medidor("dddddddd-0000-4000-8000-000000000001")
    assert hogar is not None
    assert hogar.fases_con_ti == "R"
    assert hogar.tipo_instalacion == "CONSUMO"
    assert hogar.tag_ubicacion == "Tablero Principal Hogar"

    # Planta Norte Alfa TGBT Usina y Horno
    alfa_usina = repo.obtener_instalacion_medidor("aaaaaaaa-0000-4000-8000-000000000001")
    assert alfa_usina is not None
    assert alfa_usina.fases_con_ti == "R,S,T"
    assert alfa_usina.tag_ubicacion == "TGBT Usina"

    alfa_horno = repo.obtener_instalacion_medidor("aaaaaaaa-0000-4000-8000-000000000002")
    assert alfa_horno is not None
    assert alfa_horno.fases_con_ti == "R,S,T"
    assert alfa_horno.tag_ubicacion == "TGBT Horno"

    # Planta Centro Beta TGBT Arriba y Abajo
    beta_arriba = repo.obtener_instalacion_medidor("cccccccc-0000-4000-8000-000000000001")
    assert beta_arriba is not None
    assert beta_arriba.fases_con_ti == "R,S,T"
    assert beta_arriba.tag_ubicacion == "TGBT Arriba"

    beta_abajo = repo.obtener_instalacion_medidor("cccccccc-0000-4000-8000-000000000002")
    assert beta_abajo is not None
    assert beta_abajo.fases_con_ti == "R,S,T"
    assert beta_abajo.tag_ubicacion == "TGBT Abajo"
