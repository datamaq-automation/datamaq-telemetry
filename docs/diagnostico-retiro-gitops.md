# Diagnóstico y plan: retirar GitOps y usar solo MySQL

**Fecha:** 2026-12-23 · **Epic:** 0-datamaq-orquestador#287 · **Base:** `develop` en `58a511bc`

Este documento no cambia nada: describe el estado y el plan. Los números de Issue de las tablas son del repo `0-datamaq-orquestador`. Los clientes figuran como «planta A» u «organización B».

> **Actualización del 2026-12-23 (#295).** El dueño decidió que los precios de venta vivan en `www-datamaq` (#317), así que no pasan a MySQL de telemetry.
>
> - El presupuestador de telemetry se eliminó.
> - La decisión sobre los precios (#290) salió de la Epic, que queda con 28 sub-issues.
> - De los 44 archivos relevados quedan 42: se borraron `presupuestos_router.py` y `repositorio_pricing_yaml.py`.
> - Las líneas citadas en el resto del documento son las de la base `58a511bc`.

## 1. Resumen

- **Producción y staging siguen leyendo YAML.** La migración que se cerró en datamaq-telemetry#324 dejó código, pero nunca se cargaron los datos ni se cambió el backend.
- **Pasar hoy a `mysql` rompe la aplicación.** Las plantas quedarían sin unifilar, sin zonas, sin layout y sin facturas.
- **El script de paridad da un falso «todo coincide».** Con la carga completa simulada informó cero diferencias, mientras las 24 facturas seguían sin poder leerse.
- **La corrección de energía de un medidor depende del YAML sin que se note.** Si se quita `data/` antes de cargar esa bandera en la base, el cálculo cambia sin ningún error.
- **Los datos de instalación de los medidores ya coinciden** entre YAML y base, con la única excepción de esa bandera.

| Dato | Resultado |
|---|---|
| Campos de `datamaq-data` | 134 |
| Migrados / parciales / sin destino | 9 / 86 / 39 |
| Archivos de `src/` y `scripts/` alcanzados | 44 al relevar, todos cubiertos por un sub-issue; 42 después de #295 |
| Sub-issues | 28, sin ciclos |

## 2. Cómo se verificó

- **Código:** lectura directa y búsqueda en `develop`.
- **Entornos:** solo `SELECT`, en una transacción de solo lectura, en las dos bases de la VPS. Del `.env` se consultó únicamente `TOPOLOGIA_BACKEND` y `DIR_ALMACENAMIENTO_FACTURAS`.
- **Cambio de backend:** simulación local en memoria. Se cargaron las tablas maestras leídas de cada entorno, se corrieron los scripts de carga existentes y se compararon las respuestas de los dos repositorios.
- **Tests sin `data/`:** los 45 archivos que mencionan estos datos, en una copia limpia de `develop`: 372 pasan y 4 se saltean.

**Límites de la simulación:** usa SQLite, que no aplica el largo de las columnas ni los `ENUM` como MySQL 8. No prueba rutas HTTP ni la ingesta en vivo.

## 3. Qué usa hoy cada entorno

| | Producción | Staging |
|---|---|---|
| `TOPOLOGIA_BACKEND` | sin definir → `yaml` | sin definir → `yaml` |
| `DIR_ALMACENAMIENTO_FACTURAS` | sin definir | sin definir |
| Directorio `/var/data/facturas` | no existe | no existe |
| Organizaciones / plantas / medidores | 8 / 8 / 11 | 8 / 8 / 11 |
| Zonas, layout y unifilar | 0 filas | 0 filas |
| Facturas | 24, con planta inválida | 24, con planta inválida |
| Medidores con energía corregida en la base | 0 | 0 |
| Registros de cambios de TI y de configuración | 0 y 0 | 0 y 0 |

De los 11 medidores de la base, 7 están declarados en el YAML. Los otros 4 ya se gobiernan solo desde MySQL.

### Diferencias entre YAML y MySQL

| Dato | Producción | Staging |
|---|---|---|
| Nodos del unifilar que faltan | 19 | 19 |
| Zonas que faltan | 5 | 5 |
| Posiciones de medidores que faltan | 7 | 7 |
| Documentos de factura que la aplicación no puede leer | 24 | 24 |
| Nombre de organización | 8 vacíos en la base | 6 distintos |
| Correo de contacto | 4 | 4 |
| Marca de cooperativa | 2 | 4 |
| Nombre y slug de planta | iguales | 6 distintos |
| Dirección de planta | 1 | 1 |

Las diferencias de nombre en staging pueden ser anonimización a propósito. Hay que confirmarlo antes de pisarlas (#307).

**Después de correr los scripts actuales** quedan estas diferencias, y el script de paridad no informa ninguna:

- las 24 facturas siguen sin poder leerse;
- 2 nodos reciben una potencia nominal inventada, copiada de la contratada (`seed_activos_unifilar_desde_yaml.py:79`);
- en 3 plantas cambia el orden de los nodos;
- los campos no declarados pasan de «sin dato» a texto vacío o falso.

### Qué no compara el script de paridad

Facturas, líneas de base, todos los datos del medidor (fases, corrección angular, etiqueta, tipo, alias y energía corregida), placa, detalle del interruptor, coordenadas de los nodos, orden, potencia nominal, capacidad nominal, variable relevante y ubicación geográfica. Tampoco avisa si falta la tensión nominal de un medidor. Además, usa repositorios distintos de los que usa la aplicación.

## 4. Qué se rompe al pasar hoy a `mysql`

| Qué | Efecto | Evidencia |
|---|---|---|
| Unifilar | Vacío: sin balance por nodo, sin demanda contratada ni medidores de frontera | `activos_unifilar` con 0 filas |
| Zonas y layout | Pantallas de planta vacías | tablas con 0 filas |
| Facturas | Ninguna planta tiene facturas: caen costo estimado, balance, histórico y analítica | `migrar_facturas_yaml_a_sql.py:58-59` y `:112-113` escriben una planta que no existe |
| Facturas, aun corrigiendo la planta | Se pierden potencias, energías, tarifa y desglose | `organizaciones_telemetria_repository.py:271` |
| Líneas de base | Siguen saliendo del YAML | `organizaciones_telemetria_repository.py:193` |
| Energía corregida | Sigue saliendo del YAML; sin `data/`, se apaga en silencio | `organizaciones_telemetria_repository.py:261` |
| Edición de medidores | Los campos siguen bloqueados con el mensaje «gestionado por YAML» | `datos_maestros_medidor.py:110` |
| Arranque | Sigue validando el YAML | `startup_verificaciones.py` |
| Carga del unifilar | Falla en un nodo: el texto de la fuente tiene 110 caracteres y la columna admite 64 | `activos_unifilar.fuente_dato` |

**Qué no cambia:** los datos de instalación de cada medidor que recibe la ingesta son iguales con los dos backends, en los dos entornos.

## 5. Inventario campo por campo

- **Migrado:** la columna existe y el valor coincide en los dos entornos.
- **Parcial:** hay columna, pero está vacía, tiene otro valor o el código pierde parte del dato.
- **Sin destino:** no hay columna. La tabla indica la propuesta o el descarte.

| Archivo | Campos | Migrados | Parciales | Sin destino |
|---|---|---|---|---|
| `organizaciones.yml` | 76 | 9 | 53 | 14 |
| `facturas_distribuidora.yml` | 30 | 0 | 15 | 15 |
| `transcripcion.yml` (facturas de la planta A) | 28 | 0 | 18 | 10 |
| **Total** | **134** | **9** | **86** | **39** |

#### `organizaciones.yml`

**Lee:** YAML: `loaders.py` → `organizaciones_repository.py`; MySQL: `organizaciones_telemetria_repository.py`. **Escribe:** commit a `datamaq-data`.

| Campo | Destino en MySQL | Estado | Observación |
|---|---|---|---|
| `organización.id` | `organizations.id` | migrado |  |
| `organización.nombre` | `organizations.nombre` | parcial | columna sin cargar o distinta |
| `organización.email_contacto` | `organizations.email_contacto` | parcial | columna sin cargar o distinta |
| `planta.id` | `facilities.id` | migrado |  |
| `planta.nombre` | `facilities.name` | parcial | igual en producción, distinto en staging |
| `planta.zonas[].id` | `facility_zones.id` | parcial | tabla vacía |
| `planta.zonas[].nombre` | `facility_zones.nombre` | parcial | tabla vacía |
| `planta.zonas[].coordenadas.x` | `facility_zones.posicion_x` | parcial | tabla vacía |
| `planta.zonas[].coordenadas.y` | `facility_zones.posicion_y` | parcial | tabla vacía |
| `planta.zonas[].coordenadas.ancho` | `facility_zones.ancho` | parcial | tabla vacía |
| `planta.zonas[].coordenadas.alto` | `facility_zones.alto` | parcial | tabla vacía |
| `planta.dispositivos_layout[].id` | `facility_device_layouts.id` | parcial | tabla vacía |
| `planta.dispositivos_layout[].dispositivo_id` | `facility_device_layouts.device_id` | parcial | tabla vacía |
| `planta.dispositivos_layout[].zona_id` | `facility_device_layouts.zona_id` | parcial | tabla vacía |
| `planta.dispositivos_layout[].posicion.x` | `facility_device_layouts.posicion_x` | parcial | tabla vacía |
| `planta.dispositivos_layout[].posicion.y` | `facility_device_layouts.posicion_y` | parcial | tabla vacía |
| `planta.medidores[].id` | `descartar` | sin destino | identificador interno del YAML; nadie lo usa como clave en la base |
| `planta.medidores[].dispositivo_id` | `devices.id` | migrado |  |
| `planta.medidores[].tag_ubicacion` | `devices.tag_location` | migrado |  |
| `planta.medidores[].tipo_instalacion` | `devices.installation_type` | migrado |  |
| `planta.medidores[].fases_con_ti` | `devices.phases_with_ct` | migrado |  |
| `planta.medidores[].fuente_dato` | columna nueva en devices | sin destino |  |
| `planta.nodos_unifilar[].id` | `activos_unifilar.id` | parcial | tabla vacía |
| `planta.nodos_unifilar[].nombre` | `activos_unifilar.nombre` | parcial | tabla vacía |
| `planta.nodos_unifilar[].tipo` | `activos_unifilar.tipo` | parcial | tabla vacía |
| `planta.nodos_unifilar[].tension_nominal_v` | `activos_unifilar.tension_nominal_v` | parcial | tabla vacía |
| `planta.nodos_unifilar[].device_id` | `activos_unifilar.device_id` | parcial | tabla vacía |
| `planta.nodos_unifilar[].uso_significativo` | `activos_unifilar.uso_significativo` | parcial | tabla vacía |
| `planta.nodos_unifilar[].categoria_uso` | `activos_unifilar.categoria_uso` | parcial | tabla vacía |
| `organización.es_cooperativa` | `organizations.es_cooperativa` | parcial | columna sin cargar o distinta |
| `planta.nodos_unifilar[].esquema_potencia` | `activos_unifilar.esquema_potencia` | parcial | tabla vacía |
| `planta.nodos_unifilar[].capacidad_convenida_kw` | `activos_unifilar.capacidad_convenida_kw` | parcial | tabla vacía |
| `planta.nodos_unifilar[].potencia_contratada_punta_kw` | `activos_unifilar.potencia_contratada_punta_kw` | parcial | tabla vacía |
| `planta.nodos_unifilar[].potencia_contratada_fuera_punta_kw` | `activos_unifilar.potencia_contratada_fuera_punta_kw` | parcial | tabla vacía |
| `planta.nodos_unifilar[].orden` | `activos_unifilar.orden` | parcial | tabla vacía; sin valor declarado, los empates se ordenan distinto |
| `planta.nodos_unifilar[].fuente_dato` | `activos_unifilar.fuente_dato` | parcial | tabla vacía; admite 64 caracteres y hay un texto de 110 |
| `planta.nodos_unifilar[].notas_metrologicas` | `activos_unifilar.notas_metrologicas` | parcial | tabla vacía |
| `planta.nodos_unifilar[].coordenadas.x` | `activos_unifilar.posicion_x` | parcial | tabla vacía |
| `planta.nodos_unifilar[].coordenadas.y` | `activos_unifilar.posicion_y` | parcial | tabla vacía |
| `planta.nodos_unifilar[].coordenadas.ancho` | `activos_unifilar.ancho` | parcial | tabla vacía |
| `planta.nodos_unifilar[].coordenadas.orientacion` | `activos_unifilar.orientacion` | parcial | tabla vacía |
| `planta.nodos_unifilar[].metadatos_placa.tension_nominal_v` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].metadatos_placa.categoria_tarifaria` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].metadatos_placa.frecuencia_hz` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].interruptor_cabecera.tag` | activos_unifilar.interruptor_cabecera (JSON) | parcial | tabla vacía |
| `planta.nodos_unifilar[].interruptor_cabecera.tipo` | activos_unifilar.interruptor_cabecera (JSON) | parcial | tabla vacía; la paridad solo compara el tag |
| `planta.nodos_unifilar[].interruptor_cabecera.estado` | activos_unifilar.interruptor_cabecera (JSON) | parcial | tabla vacía; la paridad solo compara el tag |
| `planta.nodos_unifilar[].parent_id` | `activos_unifilar.parent_id` | parcial | tabla vacía |
| `planta.nodos_unifilar[].es_pasante` | `activos_unifilar.es_pasante` | parcial | tabla vacía |
| `planta.nodos_unifilar[].metadatos_placa.potencia_nominal_kva` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].metadatos_placa.relacion_tension_kv` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].metadatos_placa.vsc_porcentaje` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].metadatos_placa.grupo_conexion` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].metadatos_placa.trafo_asociado_kva` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].metadatos_placa.corriente_barra_a` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].metadatos_placa.icw_ka` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].metadatos_placa.proteccion_in_a` | activos_unifilar.metadatos_placa (JSON) | parcial | tabla vacía; la paridad no lo compara |
| `planta.nodos_unifilar[].interruptor_cabecera.in_a` | activos_unifilar.interruptor_cabecera (JSON) | parcial | tabla vacía; la paridad solo compara el tag |
| `planta.nodos_unifilar[].interruptor_cabecera.icu_ka` | activos_unifilar.interruptor_cabecera (JSON) | parcial | tabla vacía; la paridad solo compara el tag |
| `planta.nodos_unifilar[].calidad_energia.thd_v_max_pct` | columna JSON nueva en activos_unifilar | sin destino | umbral de política; hoy ningún código lo lee |
| `planta.nodos_unifilar[].calidad_energia.thd_i_max_pct` | columna JSON nueva en activos_unifilar | sin destino | umbral de política; hoy ningún código lo lee |
| `planta.nodos_unifilar[].lineas_base[].id` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.nodos_unifilar[].lineas_base[].nombre` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.nodos_unifilar[].lineas_base[].activa` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.nodos_unifilar[].lineas_base[].autorizado_por` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.nodos_unifilar[].lineas_base[].congelada_en` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.nodos_unifilar[].lineas_base[].periodo_referencia_desde` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.nodos_unifilar[].lineas_base[].periodo_referencia_hasta` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.nodos_unifilar[].lineas_base[].sec_referencia_kwh_unidad` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.nodos_unifilar[].lineas_base[].potencia_base_kw` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.nodos_unifilar[].lineas_base[].tolerancia_perdidas_pct` | tabla nueva de líneas de base; el valor actual se descarta | sin destino | dato de prueba que el dueño mandó eliminar el 2026-10-10 |
| `planta.direccion` | `facilities.address` | parcial | columna sin cargar |
| `planta.medidores[].alias_ids[]` | devices.serial_number y device_uid | migrado | los alias actuales ya se resuelven por serie o MAC |
| `planta.medidores[].device_uid` | `devices.device_uid` | migrado |  |
| `planta.medidores[].correccion_angular_fases` | `devices.ct_phase_angle_offsets` | migrado | la base guarda '' donde el YAML no declara nada |
| `planta.medidores[].energia_desde_potencia_corregida` | `devices.energia_desde_potencia_corregida` | parcial | la columna existe y está en falso: hoy manda el YAML |

#### `facturas_distribuidora.yml`

**Lee:** `organizaciones_repository.py` (`_parsear_factura`); `scripts/migrar_facturas_yaml_a_sql.py`. **Escribe:** `scripts/importar_factura_distribuidora.py` imprime el bloque y una persona lo commitea.

| Campo | Destino en MySQL | Estado | Observación |
|---|---|---|---|
| `planta_id` | `facturas_distribuidora.planta_id` | parcial | la base guarda un identificador inventado, no el de la planta |
| `periodo` | `facturas_distribuidora.periodo_facturacion` | parcial | solo un proveedor cargado |
| `proveedor` | `facturas_distribuidora.distribuidora` | parcial | solo un proveedor cargado |
| `tipo_dato` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `numero_factura` | `facturas_distribuidora.numero_liquidacion` | parcial | solo un proveedor cargado |
| `importe_total_ars` | `facturas_distribuidora.total_facturado_ars` | parcial | solo un proveedor cargado |
| `tarifa` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `dias_facturados` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `potencia_contratada_punta_kw` | `facturas_distribuidora.csc_kw` | parcial | se pierde la distinción punta / fuera de punta |
| `potencia_contratada_fuera_punta_kw` | `facturas_distribuidora.csc_kw` | parcial | se pierde la distinción punta / fuera de punta |
| `potencia_adquirida_punta_kw` | `facturas_distribuidora.adquirida_kw` | parcial | solo se guarda el máximo |
| `potencia_adquirida_fuera_punta_kw` | `facturas_distribuidora.adquirida_kw` | parcial | solo se guarda el máximo |
| `importe_potencia_ars` | `facturas_distribuidora.cargos_potencia_ars` | parcial | MySQL no lo devuelve |
| `energia_registrada_punta_kwh` | `facturas_distribuidora.consumo_kwh_punta` | parcial | MySQL no lo devuelve |
| `energia_registrada_resto_kwh` | `facturas_distribuidora.consumo_kwh_resto` | parcial | MySQL no lo devuelve |
| `energia_registrada_valle_kwh` | `facturas_distribuidora.consumo_kwh_valle` | parcial | MySQL no lo devuelve |
| `energia_registrada_total_kwh` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `energia_reactiva_punta_kvarh` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `energia_reactiva_resto_kvarh` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `energia_reactiva_valle_kvarh` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `importe_neto_ars` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `importe_impuestos_ars` | `facturas_distribuidora.otros_cargos_impuestos_ars` | parcial | se guarda un residuo, no el importe de la factura |
| `fuente_archivo` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `energia_activa_total_kwh` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `importe_energia_ars` | `facturas_distribuidora.cargos_energia_ars` | parcial | sin cargar: los documentos de energía no se migraron |
| `potencia_adquirida_mem_kw` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `importe_potencia_mem_ars` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `importe_adicionales_mem_ars` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `importe_transporte_mem_ars` | columna nueva en la tabla de documentos de factura | sin destino |  |
| `importe_otros_cargos_mem_ars` | columna nueva en la tabla de documentos de factura | sin destino |  |

#### `transcripcion.yml` (facturas de la planta A)

**Lee:** solo `scripts/migrar_facturas_yaml_a_sql.py`. **Escribe:** transcripción manual.

| Campo | Destino en MySQL | Estado | Observación |
|---|---|---|---|
| `periodo` | `facturas_distribuidora.periodo_facturacion` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `fuente_archivo` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |
| `lsp` | `facturas_distribuidora.numero_liquidacion` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `emision` | `facturas_distribuidora.fecha_emision` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `vencimiento` | `facturas_distribuidora.fecha_vencimiento` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `lectura_cierre` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |
| `csc_kw` | `facturas_distribuidora.csc_kw` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `adquirida_kw` | `facturas_distribuidora.adquirida_kw` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `lectura_adquirida` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |
| `drp_kw` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |
| `drfp_kw` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |
| `recargo_exceso_kw` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |
| `cargo_fijo_ars` | `facturas_distribuidora.cargos_potencia_ars` | parcial | sumado: se pierde el desglose |
| `cap_sum_conv_ars` | `facturas_distribuidora.cargos_potencia_ars` | parcial | sumado: se pierde el desglose |
| `cap_sum_adquirida_ars` | `facturas_distribuidora.cargos_potencia_ars` | parcial | sumado: se pierde el desglose |
| `recargo_exceso_ars` | `facturas_distribuidora.recargo_exceso_ars` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `energia_restantes_kwh` | `facturas_distribuidora.consumo_kwh_resto` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `energia_restantes_ars` | `facturas_distribuidora.cargos_energia_ars` | parcial | sumado: se pierde el desglose |
| `energia_valle_kwh` | `facturas_distribuidora.consumo_kwh_valle` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `energia_valle_ars` | `facturas_distribuidora.cargos_energia_ars` | parcial | sumado: se pierde el desglose |
| `energia_punta_kwh` | `facturas_distribuidora.consumo_kwh_punta` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `energia_punta_ars` | `facturas_distribuidora.cargos_energia_ars` | parcial | sumado: se pierde el desglose |
| `reactiva_kvarh` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |
| `reactiva_ars` | `facturas_distribuidora.penalizacion_reactiva_ars` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `subtotal_cargos_netos_ars` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |
| `total_hasta_vencimiento_ars` | `facturas_distribuidora.total_facturado_ars` | parcial | cargado con un identificador de planta inventado: inalcanzable |
| `total_post_vencimiento_ars` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |
| `observacion` | tabla de documentos de factura (columna o detalle JSON) | sin destino |  |

### Otros archivos de `datamaq-data`

| Archivo | Destino |
|---|---|
| 36 PDFs de facturas | Volumen de la VPS (#301, #306) |
| `pricing_structure.yaml` (**no está versionado**, solo existe en desarrollo) | Fuera de telemetry: módulo de precios de `www-datamaq` (#317) |
| `scripts/validate_ti_schema.py` | Se descarta: su regla de fuente obligatoria pasa a la API (#299) |
| `scripts/verify-branch.sh`, `README.md`, `CLAUDE.md`, `.gitignore` | Se archivan con el repo (#313) |

### Campos que el código admite y nadie carga hoy

`zona_horaria` y `slug` de la planta, `corriente_nominal_ti_a` y `variable_relevante`. Los cubre #292; el slug se sigue calculando a partir del nombre.

## 6. Dónde se usa

### Código (`src/`)

| Archivo | Líneas |
|---|---|
| `src/adapters/gateways/dispositivos_datos_maestros_gateway.py` | 7, 11, 15, 27, 32, 33 |
| `src/application/dtos/planta_estructura_dto.py` | 237 |
| `src/application/dtos/telemetria_dto.py` | 89 |
| `src/application/services/energia_potencia_corregida.py` | 4 |
| `src/application/use_cases/consultar_ahorros_cusum.py` | 167 |
| `src/application/use_cases/gestionar_dispositivos.py` | 32, 221, 225 |
| `src/application/use_cases/ingesta/ingestar_automate.py` | 214 |
| `src/domain/sge/entities.py` | 68 |
| `src/domain/telemetria/entities.py` | 58, 333, 334 |
| `src/domain/telemetria/ports.py` | 245 |
| `src/domain/telemetria/servicios/datos_maestros_medidor.py` | 13, 110 |
| `src/infrastructure/fastapi/dependencies.py` | 8, 71, 82, 85, 86, 97, 99, 100 |
| `src/infrastructure/fastapi/device_ownership.py` | 28, 29, 43, 44, 47, 48 |
| `src/infrastructure/fastapi/routes/admin_router.py` | 101 |
| `src/infrastructure/fastapi/routes/presupuestos_router.py` (eliminado en #295) | 17 |
| `src/infrastructure/fastapi/routes/sge_router.py` | 383, 424 |
| `src/infrastructure/fastapi/routes/system_router.py` | 38, 47, 51, 157, 161 |
| `src/infrastructure/fastapi/server.py` | 95, 173 |
| `src/infrastructure/fastapi/startup_verificaciones.py` | 13, 16, 23, 30 |
| `src/infrastructure/paho_mqtt/mqtt_listener.py` | 15, 50, 374, 375, 377 |
| `src/infrastructure/settings/config.py` | 44, 134, 177 |
| `src/infrastructure/sqlalchemy/models.py` | 361 |
| `src/infrastructure/sqlalchemy/repositories/activos_unifilar_repository.py` | 13 |
| `src/infrastructure/sqlalchemy/repositories/organizaciones_telemetria_repository.py` | 38, 194, 196, 266, 268 |
| `src/infrastructure/yaml/loaders.py` | 1, 20, 33, 35, 233, 239, 248 |
| `src/infrastructure/yaml/repositories/organizaciones_repository.py` | 1, 25, 96, 234, 235, 239 |
| `src/infrastructure/yaml/repositorio_pricing_yaml.py` (eliminado en #295) | 1, 29, 30, 39, 41, 46, 49, 64 |
| `src/infrastructure/yaml/verificador_facturas.py` | 1, 8, 68, 69, 79 |
| `src/infrastructure/yaml/verificador_slugs_planta.py` | 1, 7, 12, 20 |
| `src/infrastructure/yaml/verificador_unifilar.py` | 1, 7, 12, 21 |

### Scripts

| Archivo | Líneas |
|---|---|
| `scripts/activar_suscripcion_manual.py` | 14, 22, 37, 41 |
| `scripts/backfill_configuracion_dispositivos.py` | 4, 7, 210, 211 |
| `scripts/deploy-server.sh` | 176, 208, 209, 212, 213, 215, 216, 220 |
| `scripts/detect_ti_changes.py` | 26 |
| `scripts/exportar_instalacion_medidores.py` | 3, 26, 27, 43 |
| `scripts/exportar_organizaciones_yaml.py` | 109, 139 |
| `scripts/gestionar_usuario_organizacion.py` | 16, 38, 76, 92 |
| `scripts/importar_factura_distribuidora.py` | 3, 86, 105 |
| `scripts/migrar_facturas_yaml_a_sql.py` | 140, 141 |
| `scripts/migrar_organizaciones_yaml_a_sql.py` | 35, 36, 44, 46, 47, 150, 152, 164, 334, 335 |
| `scripts/provision_confeccionadora.py` | 48, 49, 171, 185, 188 |
| `scripts/seed_activos_unifilar_desde_yaml.py` | 4, 32, 33, 47, 152 |
| `scripts/seed_cliente.py` | 4, 53, 54, 117, 131, 140 |
| `scripts/validate_topology.py` | 3, 154 |
| `scripts/validate_unifilar_yaml.py` | 7, 149 |
| `scripts/verificar_paridad_organizaciones.py` | 4, 30, 31, 39, 45, 320, 321 |

### Tests

| Archivo | Líneas |
|---|---|
| `tests/integration/test_consultas_por_request_unifilar.py` | 3, 21, 22, 48, 94, 95 |
| `tests/integration/test_oauth_api.py` | 662 |
| `tests/integration/test_superadmin_auditoria_y_fk_ti.py` | 55 |
| `tests/unit/infrastructure/test_organizaciones_telemetria_repository.py` | 168, 172 |
| `tests/unit/test_activos_unifilar_repository.py` | 26 |
| `tests/unit/test_api_calibracion_y_export_yaml.py` | 185, 198, 215 |
| `tests/unit/test_backfill_devices.py` | 93 |
| `tests/unit/test_cache_yaml.py` | 1, 3, 4, 14, 15, 53, 54, 61, 63, 71, 72, 82 y 10 más |
| `tests/unit/test_cal1_manejo_errores.py` | 10 |
| `tests/unit/test_calcular_presupuesto_obra.py` (eliminado en #295) | 6, 27 |
| `tests/unit/test_conectividad_automate_cableada.py` | 41 |
| `tests/unit/test_configuracion_almacenamiento_facturas.py` | 16, 17 |
| `tests/unit/test_correccion_angular_ti.py` | 72 |
| `tests/unit/test_corriente_nominal_ti.py` | 4, 20, 25, 31, 37 |
| `tests/unit/test_datos_maestros_medidor.py` | 8, 13, 19, 54, 57, 67, 74, 84, 85, 90, 91, 95 y 11 más |
| `tests/unit/test_dispositivos_area_mapping.py` | 8, 12 |
| `tests/unit/test_energia_potencia_corregida.py` | 3, 247, 263 |
| `tests/unit/test_factura_distribuidora.py` | 10, 153, 158, 164, 171, 178, 183, 234, 235 |
| `tests/unit/test_factura_distribuidora_sql.py` | 147, 148 |
| `tests/unit/test_glosario_ti_compatibilidad.py` | 3, 10, 26, 27 |
| `tests/unit/test_migrar_facturas_yaml_a_sql.py` | 20, 22, 38, 40 |
| `tests/unit/test_migrar_organizaciones_yaml_a_sql.py` | 29, 31, 76, 135, 139, 150, 154 |
| `tests/unit/test_monitor_potencia_tuya.py` | 217 |
| `tests/unit/test_mqtt_buffer_resiliencia.py` | 145 |
| `tests/unit/test_nodo_unifilar_potencia_contratada.py` | 6, 7, 56 |
| `tests/unit/test_nomenclatura_estructurada.py` | 14, 15 |
| `tests/unit/test_orden_fases_llega_a_ingesta.py` | 15, 19, 20, 94, 104, 118 |
| `tests/unit/test_organizaciones_router.py` | 121 |
| `tests/unit/test_parametros_regulatorios.py` | 266 |
| `tests/unit/test_parser_factura_distribuidora.py` | 767, 812 |
| `tests/unit/test_penalizacion_reactiva_edelap.py` | 9 |
| `tests/unit/test_presupuestos_router.py` (eliminado en #295) | 13 |
| `tests/unit/test_relacion_transformacion_datos_reales.py` | 3, 17, 22 |
| `tests/unit/test_seed_activos_unifilar.py` | 20, 99 |
| `tests/unit/test_seguridad_facility_access.py` | 73 |
| `tests/unit/test_sge_endpoints_iso50001.py` | 16, 52, 134 |
| `tests/unit/test_sge_planes_accion.py` | 27, 145 |
| `tests/unit/test_sge_reporte_ejecutivo.py` | 25, 78 |
| `tests/unit/test_slug_planta.py` | 4, 5, 52, 58, 64, 69 |
| `tests/unit/test_smoke_post_deploy.py` | 98, 133, 135, 137, 140 |
| `tests/unit/test_thd_i_fiable_capas.py` | 9, 93, 109 |
| `tests/unit/test_unifilar_tgbt.py` | 14, 133, 213, 241 |
| `tests/unit/test_verificador_facturas.py` | 7 |
| `tests/unit/test_verificador_unifilar.py` | 7, 8, 24 |
| `tests/unit/test_verificar_propiedad_dispositivo.py` | 34 |
| `tests/unit/test_ws_observabilidad.py` | 76 |
| `tests/unit/test_yaml_organizaciones_repository.py` | 3, 4, 49, 110, 137, 229, 270, 299 |
| `tests/unit/test_zona_horaria_planta.py` | 5, 14 |

Hay además 1 archivo(s) cuyo nombre identifica a un cliente; no se listan acá.

### CI y despliegue (`.github/`)

Sin menciones.

### Migraciones (solo comentarios históricos)

| Archivo | Líneas |
|---|---|
| `alembic/versions/b1c2d3e4f5a6_add_identity_to_organizations.py` | 8 |
| `alembic/versions/k5l6m7n8o9p0_drop_unifilar_nodes_table.py` | 3 |
| `alembic/versions/n8o9p0q1r2s3_user_facility_access.py` | 6 |
| `alembic/versions/o9p0q1r2s3t4_drop_facility_zones_layouts.py` | 3, 5 |
| `alembic/versions/p0q1r2s3t4u5_organizations_solo_suscripcion.py` | 4, 34 |
| `alembic/versions/q1r2s3t4u5v6_drop_device_groups.py` | 5 |

### Documentación de telemetry

| Archivo | Líneas |
|---|---|
| `AGENTS.md` | 86, 88, 89, 108, 154, 155, 157 |
| `CHANGELOG.md` | 22, 35, 46 |
| `CONVENTIONS.md` | 44, 45, 74 |
| `README.md` | 22, 87, 90, 92, 233, 265 |
| `docs/README.md` | 49 |
| `docs/arquitectura-puertos-y-flujo-mqtt.md` | 40, 45, 52, 63, 64, 65, 66, 67, 93, 109, 152 |
| `docs/arquitectura-sge-isa95.md` | 5, 56, 61, 62, 152 |
| `docs/auditoria-gap-iso50001.md` | 22, 26, 38 |
| `docs/captura_banco_automate.md` | 52, 94 |
| `docs/diagnostico_ti.md` | 297 |
| `docs/frontend-integration-guide.md` | 66, 97, 327, 345, 348 |
| `docs/informe-cambios-contrato-facturas.md` | 4, 12, 42 |
| `docs/ops/src-permisos-drop-in.md` | 21 |
| `docs/runbook-release.md` | 20, 33 |
| `spec.md` | 237, 238, 239, 240, 254 |
| `specs/ci-cd-deuda-dependencias.md` | 183 |
| `specs/deploy-dumps-y-rollback.md` | 31, 37, 38, 39 |
| `specs/desacoplamiento-facturas-distribuidora-mem.md` | 6, 24, 34, 35, 36, 85, 90, 104 |
| `specs/energia-registrada-edelap.md` | 4, 41, 49, 61, 68, 143, 144, 147, 157, 159, 193 |
| `specs/factura-distribuidora.md` | 9, 71, 77, 79, 80, 243, 244, 248, 276, 280, 281, 284 y 8 más |
| `specs/facturacion-integral-cammesa-mem.md` | 32, 33, 45, 46, 117, 127, 141, 153, 154 |
| `specs/ingesta-harmonics-thd.md` | 17 |
| `specs/nilm-fase3-integracion.md` | 14 |
| `specs/pivot-suscripcion.md` | 15 |
| `specs/potencia-contratada-y-adquirida.md` | 18, 34, 103, 133 |
| `specs/reporte-diario-telegram-json.md` | 68, 92, 159 |
| `specs/saas-gratuito-consultoria.md` | 13, 291 |
| `specs/slugs-legibles-en-url.md` | 21, 22, 25, 42, 44, 65, 68 |
| `specs/spec-issue-23.md` | 26, 74 |
| `specs/spec-ti-glosario.md` | 34, 69, 91 |
| `specs/tarifas-en-sql.md` | 25, 27, 74 |
| `specs/thd-visualizacion-calidad-energia.md` | 5, 32, 52 |
| `specs/unifilar-latencia-resumen-historico.md` | 27, 48, 63, 64 |

### Repo `app-datamaq`

| Archivo | Líneas |
|---|---|
| `docs/contratos-api.md` | 458 |
| `specs/desacoplamiento-facturas-distribuidora-mem.md` | 61 |
| `specs/factura-distribuidora.md` | 93 |
| `specs/facturas-planta-alfa-datos-reales.md` | 24 |
| `specs/modelo-tecnico-cooperativas.md` | 16 |
| `specs/mt_voltage_visualization.md` | 17 |
| `specs/observabilidad-logging.md` | 87 |
| `tests/unit/contratoDispositivos.test.ts` | 46 |

### Repo `datamaq-sgc`

| Archivo | Líneas |
|---|---|
| `01-contexto-y-alcance/DQ-01-contexto-organizacion.md` | 15 |
| `05-operacion/PR-04-diseno-desarrollo-software.md` | 13, 33 |
| `05-operacion/PR-08-control-de-cambios.md` | 21 |
| `06-evaluacion/DQ-15-indicadores-y-satisfaccion.md` | 23 |
| `08-seguridad-informacion/SGSI-03-declaracion-aplicabilidad-soa.md` | 125 |
| `08-seguridad-informacion/SGSI-05-desarrollo-seguro-y-cambios-ci.md` | 12, 47 |
| `plantillas/FR-11-inventario-activos-informacion.md` | 18 |

### Repo `www-datamaq`

Sin menciones.

### Repo `www-cybersyn`

Sin menciones.

### Repo orquestador (documentos vigentes; no se listan `decisions/`, `specs/` ni `TODO.md`)

| Archivo | Líneas |
|---|---|
| `AGENTS.md` | 6, 108 |
| `CONTRIBUTING.md` | 3 |
| `.agents/GOTCHAS.md` | 43, 44, 102, 104, 115, 116, 133, 134, 136 |
| `docs/evaluaciones/2026-12-20_telemetry-sgen-sgc.md` | 36, 48, 182 |
| `docs/historial-protocolos.md` | 32, 310, 311, 575, 695 |
| `docs/historial/TODO-hasta-2026-10-10.md` | 23, 41, 100, 104, 112, 145, 146, 196, 202, 256, 266, 307 y 40 más |
| `docs/operacion-telemetry/docs/guia-configuracion-automate-planta.md` | 99 |
| `docs/operacion-telemetry/docs/informe-respuesta-tgbt-permisos-planta.md` | 13, 27, 148 |
| `docs/operacion-telemetry/docs/informe-respuesta-unifilar-v2.md` | 13 |
| `docs/operacion-telemetry/docs/plan-conexion-medidor-2-los-constituyentes.md` | 8, 37 |
| `docs/operacion-telemetry/docs/topologia-medidores.md` | 4, 35, 69, 72 |
| `docs/runbook-runner-autoalojado.md` | 69 |

Hay además 1 archivo(s) cuyo nombre identifica a un cliente; no se listan acá.

## 7. Qué da GitOps y cómo se reemplaza

| Hoy, con git | Con MySQL | Sub-issue |
|---|---|---|
| Historial con autor y fecha | Auditoría con valor anterior, nuevo, autor, motivo y fuente | #299, #300, #303 |
| Revisión antes de aplicar | La define el dueño | #288 |
| Vuelta atrás con `git revert` | Reponer el valor anterior desde la auditoría | #299 |
| Copia fuera del servidor | Exportación cifrada con el respaldo, y restauración probada | #297 |
| Comparar dos fechas | Comparar dos exportaciones | #297 |
| Validación del archivo | Validación al guardar | #303, #301 |

**La auditoría por git tampoco funcionaba.** `detect_ti_changes.py` busca el YAML en el repo de telemetry, que lo ignora, y usa la clave `dispositivos` cuando el archivo dice `medidores`. Por eso su tabla está vacía en los dos entornos.

## 8. Por qué #324 y #331 se cerraron sin terminar

1. **Se cerró por código mergeado, no por el estado de los entornos.** La carga y el cambio de backend quedaron como instrucciones en una decisión y nadie los ejecutó.
2. **La verificación daba bien aunque faltaran datos.** El script no compara lo que no conoce.
3. **El cierre de #331 afirma algo que no pasó.** Dice que `deploy-server.sh` dejó de clonar `datamaq-data`; las líneas 207 a 224 lo siguen haciendo.
4. **Lo pendiente se delegó a otra Epic.** Las líneas de base pasaron a #338, que se cerró sin moverlas.
5. **El valor por defecto seguro ocultó el problema.** Con `yaml` todo funciona, así que nadie notó que faltaba el último paso.

**Criterio nuevo:** cada sub-issue se cierra con la salida de su verificación pegada. La Epic se cierra solo con 14 días de producción en MySQL, los entornos funcionando sin `data/` y cero referencias en el código.

## 9. Plan por etapas

| Etapa | Contenido | Sub-issues |
|---|---|---|
| 0 | Decisiones del dueño | #288, #289 |
| 1 | Completar el esquema y la lectura | #291, #292, #293, #294, #295, #296, #302 |
| 2 | Carga y resguardo | #298, #297 |
| 3 | Escritura por API, herramientas y tests | #299, #300, #303, #301, #304, #305 |
| 4 | Staging y PDFs | #306, #307 |
| 5 | Producción | #308, #309 |
| 6 | Quitar el código YAML | #310, #312 |
| 7 | Cierre | #313, #314, #315, #316, #311 |

Hasta la etapa 5, cada paso se puede desplegar sin cambiar lo que ven los clientes.

**Cambios respecto del plan pedido:**

- **La paridad va primero.** Sin un verificador confiable no se puede demostrar que lo demás funciona.
- **La carga en producción va separada del cambio de backend.** Así se puede comparar durante 7 días sin riesgo.
- **Durante los 14 días de observación no se editan datos por API.** Así, volver a `yaml` no pierde cambios.
- **Los PDFs se copian después de tener la carga por API**, para registrar cada ruta una sola vez.

### Dependencias

En un orden válido de ejecución:

| Issue | Trabajo | Depende de |
|---|---|---|
| #288 | [Decisión dueño] Quién edita los datos maestros y con qué control, sin la revisión por PR | — |
| #289 | [Decisión dueño] PDFs de facturas: destino, retención y qué hacer con el historial de git | — |
| #291 | test(topologia): verificador de paridad que compare lo que la app lee, método por método | — |
| #292 | feat(topologia): completar el esquema de topología en MySQL (solo expansión) | — |
| #293 | feat(sge): tabla de líneas de base (EnB) y lectura desde MySQL | — |
| #294 | feat(facturas): modelo de documento de factura sin pérdida y con la planta real | — |
| #295 | refactor(presupuestos): eliminar el presupuestador de telemetry | — |
| #296 | refactor(topologia): que el backend MySQL no lea ningún YAML | #292, #293, #294 |
| #297 | feat(datos): copia legible y restaurable de los datos maestros | #292, #293, #294 |
| #298 | feat(topologia): una sola carga idempotente de YAML a MySQL, completa y con simulación | #291, #292, #294, #296 |
| #299 | feat(dispositivos): editar la instalación del medidor por API, con motivo y auditoría | #296, #288 |
| #300 | feat(topologia): alta y edición de organizaciones, plantas, zonas y layout por API | #296, #288 |
| #301 | feat(facturas): cargar la factura por API, con su PDF | #294, #296, #288, #289 |
| #302 | refactor(arranque): verificaciones, health y sincronización según el backend activo | #296 |
| #303 | feat(topologia): edición del unifilar y de las líneas de base por API | #300, #293 |
| #304 | refactor(scripts): que las herramientas operativas lean de MySQL | #296, #300 |
| #305 | test: suite completa sobre MySQL, con datos ficticios | #296, #302 |
| #306 | ops: mover los PDFs de facturas al volumen de la VPS | #289, #301 |
| #307 | ops(staging): cargar los datos y conmutar a MySQL | #291, #298, #302, #305, #297 |
| #308 | ops(producción): cargar los datos en MySQL, sin conmutar | #307 |
| #309 | ops(producción): conmutar a MySQL y observar 14 días | #308, #299, #300, #303, #301, #304 |
| #310 | refactor: eliminar el código YAML y la variable `TOPOLOGIA_BACKEND` | #309, #295, #305 |
| #311 | docs(app): referencias a la fuente de la topología | #309 |
| #312 | chore(deploy): quitar `data/` y la detección de cambios por git del despliegue | #310 |
| #313 | ops: retirar `data/` de los servidores y archivar `datamaq-data` | #312, #306 |
| #314 | docs(telemetry): documentación sin GitOps | #312 |
| #315 | docs(orquestador): protocolos y trampas sin `datamaq-data` | #313 |
| #316 | docs(sgc): reflejar el retiro de `datamaq-data` en el SGC | #313 |

## 10. Riesgos y prueba de cada uno

| Riesgo | Qué puede pasar | Prueba de que no cambia |
|---|---|---|
| Cálculo de energía | Un medidor deja de corregir la energía sin avisar | Reprocesar un período cerrado con los dos backends: misma energía por medidor y por planta. La lista de medidores corregidos es igual (#296, #309) |
| Factor de potencia | Cambia la penalización por reactiva | Mismo factor de potencia y misma penalización por mes con facturas de los dos backends (#294) |
| Relación de TI | Escala equivocada | `ct_ratio` ya sale solo de la base y hoy no tiene valores cargados: comprobar que la carga no lo toca (#298) |
| Corrección angular | «Sin dato» se confunde con texto vacío | Misma potencia activa por fase con las mismas lecturas crudas, con y sin corrección (#296) |
| EnB y CUSUM | Se arrastra la línea de base de prueba o cambia la serie | Misma serie de CUSUM con una EnB de ejemplo en los dos backends; la de prueba no se carga (#293) |
| Acceso por organización | Una planta mal asignada expone datos de otra organización | Matriz de cada usuario contra cada planta y medidor: mismas respuestas 200 y 404 (#300, #307, #309) |

## 11. PDFs de facturas

- **Hoy:** 36 archivos en `datamaq-data`, con copia en los dos servidores dentro del árbol de la aplicación.
- **Destino propuesto:** un volumen fuera del árbol del código, con directorio 750 y archivos 640.
- **Acceso:** descarga por API, con control por organización.
- **Integridad:** huella SHA-256 guardada con cada factura.
- **Respaldo:** dentro de la copia cifrada fuera del servidor, con una restauración probada.
- **Historial de git:** los PDFs siguen en el historial aunque se borren del repo. Recomendación: archivar el repo privado sin reescribirlo. La alternativa es irreversible. Decide el dueño en #289.

## 12. Cruce de archivos y sub-issues

| Archivo | Sub-issue |
|---|---|
| `scripts/activar_suscripcion_manual.py` | #304 |
| `scripts/backfill_configuracion_dispositivos.py` | #298 |
| `scripts/deploy-server.sh` | #312 |
| `scripts/detect_ti_changes.py` | #312 |
| `scripts/exportar_instalacion_medidores.py` | #304 |
| `scripts/exportar_organizaciones_yaml.py` | #298 |
| `scripts/gestionar_usuario_organizacion.py` | #304 |
| `scripts/importar_factura_distribuidora.py` | #301 |
| `scripts/migrar_facturas_yaml_a_sql.py` | #294 |
| `scripts/migrar_organizaciones_yaml_a_sql.py` | #298 |
| `scripts/provision_confeccionadora.py` | #304 |
| `scripts/seed_activos_unifilar_desde_yaml.py` | #298 |
| `scripts/seed_cliente.py` | #304 |
| `scripts/validate_topology.py` | #304 |
| `scripts/validate_unifilar_yaml.py` | #304 |
| `scripts/verificar_paridad_organizaciones.py` | #291 |
| `src/adapters/gateways/dispositivos_datos_maestros_gateway.py` | #310 |
| `src/application/dtos/planta_estructura_dto.py` | #303 |
| `src/application/dtos/telemetria_dto.py` | #303 |
| `src/application/services/energia_potencia_corregida.py` | #299 |
| `src/application/use_cases/consultar_ahorros_cusum.py` | #293 |
| `src/domain/sge/entities.py` | #294 |
| `src/domain/telemetria/entities.py` | #292 |
| `src/domain/telemetria/ports.py` | #300 |
| `src/domain/telemetria/servicios/datos_maestros_medidor.py` | #299 |
| `src/infrastructure/fastapi/dependencies.py` | #310 |
| `src/infrastructure/fastapi/device_ownership.py` | #296 |
| `src/infrastructure/fastapi/routes/admin_router.py` | #299 |
| `src/infrastructure/fastapi/routes/presupuestos_router.py` | #295 (eliminado) |
| `src/infrastructure/fastapi/routes/sge_router.py` | #293 |
| `src/infrastructure/fastapi/routes/system_router.py` | #302 |
| `src/infrastructure/fastapi/startup_verificaciones.py` | #302 |
| `src/infrastructure/paho_mqtt/mqtt_listener.py` | #302 |
| `src/infrastructure/settings/config.py` | #310 |
| `src/infrastructure/sqlalchemy/models.py` | #292 |
| `src/infrastructure/sqlalchemy/repositories/activos_unifilar_repository.py` | #296 |
| `src/infrastructure/sqlalchemy/repositories/organizaciones_telemetria_repository.py` | #296 |
| `src/infrastructure/yaml/__init__.py` | #310 |
| `src/infrastructure/yaml/loaders.py` | #310 |
| `src/infrastructure/yaml/repositories/organizaciones_repository.py` | #310 |
| `src/infrastructure/yaml/repositorio_pricing_yaml.py` | #295 (eliminado) |
| `src/infrastructure/yaml/verificador_facturas.py` | #301 |
| `src/infrastructure/yaml/verificador_slugs_planta.py` | #302 |
| `src/infrastructure/yaml/verificador_unifilar.py` | #302 |

## 13. Sin verificar

- **Precios en los servidores: resuelto.** Se verificó que no había archivo de precios ni variable que lo indicara: el presupuestador respondía con importes de ejemplo. Se eliminó en #295.
- **Carga en MySQL 8 real.** La simulación usó SQLite (#298).
- **Restauración del respaldo.** Hay copia fuera del servidor, pero sin una restauración probada (#297).
- **Si las diferencias de nombre en staging son anonimización** (#307).
