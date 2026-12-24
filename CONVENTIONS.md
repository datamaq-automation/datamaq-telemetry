# CONVENTIONS.md - Guía de Estilo y Convenciones de Desarrollo (Datamaq Telemetry)

## 1. Stack Tecnológico & Arquitectura
* **Lenguaje:** Python 3.12 con tipado estricto (`typing`, `Annotated`, `dataclasses`).
* **Arquitectura:** Clean Architecture (Robert C. Martin / Ports & Adapters) + Domain-Driven Design (DDD).
* **Framework Web:** FastAPI (asíncrono, OpenAPI autodocumentado).
* **Broker & Ingesta:** Mosquitto MQTT + `paho-mqtt`.
* **Base de Datos:** MySQL  (relacional con índices de series temporales) + SQLAlchemy 2.0.
* **Validación & Serialización:** Pydantic v2 (`BaseModel`, `Field`, `ConfigDict`).
* **Configuración:** `pydantic-settings` (`BaseSettings`, `SettingsConfigDict`).
* **Testing:** `pytest`.
* **Linter & Formatter:** `ruff` y `pyright`.

---

## 2. Estructura de Directorios (Clean Architecture & DDD Temático)
```
src/
├── domain/{tematica}/     # Dominio puro: entities, value_objects, services (o servicios/), ports, exceptions
├── application/           # use_cases/, dtos/ (Pydantic v2) y mappers/
├── adapters/              # gateways/ y presenters/, sin frameworks web
├── infrastructure/        # Una carpeta por librería: fastapi/, sqlalchemy/, paho_mqtt/, yaml/, settings/…
└── main.py                # Entrypoint ASGI (app = create_app())
```

Los datos maestros van en `data/`, en la raíz: es otro repositorio (`datamaq-data`).

---

## 3. Convenciones Críticas
1. **Regla de Dependencia en Clean Architecture:**
   * Las capas internas (`domain`) nunca deben importar de capas externas (`application`, `adapters`, `infrastructure`).
   * `application` solo depende de `domain`, `pydantic` y `structlog`.
   * `adapters` depende de `application` y `domain` (nunca de `infrastructure` ni frameworks web).
   * `infrastructure` aísla frameworks y bases de datos (`fastapi`, `sqlalchemy`, `paho-mqtt`).
2. **Imports Absolutos:** Siempre `from src....`, nunca imports relativos.
3. **`__init__.py` de 0 bytes:** Todos los `__init__.py` en `src/` y `tests/` deben tener exactamente 0 bytes.
4. **Commits:** Conventional Commits (`feat:`, `fix:`, `refactor:`, `test:`, `docs:`).
5. **Qué va en el YAML y qué en MySQL.** *Si lo define un ingeniero con un plano en la mano y cambia con una obra, es dato maestro → YAML versionado. Si lo produce el sistema operando o un usuario en el día a día, es dato transaccional → MySQL. Nada vive en los dos lados.* Corolario: un endpoint que no persiste no existe (la estructura de planta se edita por commit, no por API).

   | Dato | Dónde | Por qué |
   |---|---|---|
   | Organización (identidad), planta, zona, layout, unifilar | YAML | Estructura ISA-95; cambia con obras; necesita revisión y fuente citada. |
   | Instalación del medidor (tag, tipo, fases con TI) y contrato (categoría tarifaria, reactiva) | YAML, con precedencia sobre MySQL cuando se declara | Puesta en servicio y contrato con la distribuidora. El contrato va en la `acometida`, no en el medidor. `PATCH` responde 422 sobre campos gobernados. |
   | Suscripción (plan, PRO, modo free) | MySQL (`organizations`) | Estado comercial con fecha de vencimiento. |
   | Registro y runtime del medidor (MAC, serie, firmware, `last_seen`, estado) | MySQL | Auto-descubierto por MQTT y actualizado por el equipo. |
   | Usuarios, accesos, telemetría, alertas, eventos, paradas, campañas, cargas, máquinas (umbrales calibrados) | MySQL | Operación y contenido de usuario. |
   | `machines.name`, catálogo `plans` | MySQL (deuda: son maestros, migrar cuando toque) | Requieren decisiones del frontend y del CEO. |

6. **Datos físicos declarativos (`data/*.yml`): sin fuente, sin campo.** Todo número físico de planta (kVA de placa, kW contratados, tensión nominal, relación de TI, coordenadas) necesita una fuente verificable — placa, factura, plano, medición — citada en un comentario del YAML. Si no la hay, el campo **se omite** (el dominio lo trata como `None`, la API devuelve `null`); jamás se estima ni se "completa". Un LLM que rellena un YAML de planta no es una fuente. Antecedente: el 2026-09-13 se borraron potencias nominales de trafos inventadas por un LLM que contradecían la medición real.

---

## 4. Convenciones de Nomenclatura en DTOs y Metrología

Para garantizar consistencia entre el backend (`datamaq-telemetry`) y el frontend (`app-datamaq`), los campos de datos siguen las siguientes reglas de sufijos:

* **Magnitudes Eléctricas:**
  * Potencia activa instantánea: `_W` (Vatios, ej. `potencia_activa_total_W`, `net_active_power_W`).
  * Potencia reactiva instantánea: `_VAR` (Volt-Amperios Reactivos, ej. `potencia_reactiva_total_VAR`).
  * Potencia aparente instantánea: `_VA` (Volt-Amperios, ej. `potencia_aparente_total_VA`).
  * Potencia de compensación calculada: `_kvar` (kVAr, ej. `potencia_reactiva_a_compensar_kvar`, `banco_sugerido_kvar`).
  * Tensiones: `_V` (Voltios RMS, ej. `voltage_V`, `voltage_linea_V`, `tension_neutro_estimada_V`).
  * Corrientes: `_A` (Amperios RMS, ej. `current_A`, `corriente_neutro_estimada_A`).
  * Energías acumuladas: `_kwh` / `_kvarh` (kWh / kVARh).
* **Porcentajes y Distorsión Armónica:**
  * Desbalances: `_porcentaje` (ej. `desbalance_tension_porcentaje`, `desbalance_corriente_porcentaje`).
  * Distorsión armónica: `_pct` (ej. `thd_v_pct`, `thd_i_pct`, `thd_v_promedio_pct`).
* **Valores Económicos:**
  * Moneda local argentina: `_ars` (ej. `penalizacion_estimada_ars`, `precio_mensual_ars`).
* **Identificadores Polimórficos:**
  * El parámetro `{device_id}` en rutas REST acepta indistintamente UUID v4 (`725dfb4c-...`) o dirección MAC del hardware (`D48C49005301` o `d4:8c:49:00:53:01`).
* **Semántica de Métodos HTTP:**
  * `PATCH`: Modificación parcial de metrología/configuración (`/api/v1/dispositivos/{id}`) o resolución de estados (`/api/v1/alertas/{id}/resolver`).
  * `PUT`: Reemplazo idempotente de un conjunto (ej. `/api/v1/usuarios/{id}/plantas`).

---

## 5. Versionado de API y Compatibilidad con el Frontend

Todo endpoint de negocio vive bajo `/api/{version}/{recurso}` (ej. `/api/v1/telemetria`, `/api/v1/dispositivos`). Excepciones explícitas fuera de este esquema:
* Sondas de infraestructura: `/health`, `/health/live`, `/health/ready`, `/favicon.ico` — consumidas por balanceadores/monitores externos al contrato de negocio, no se versionan.
* WebSocket `/ws/live` — la versión de un contrato de conexión persistente no se resuelve por URL; queda fuera de este esquema hasta que se defina un mecanismo propio (ej. negociación de subprotocolo).

**La versión es por router/recurso, no global.** Un cambio incompatible en un recurso (ej. `telemetria`) se resuelve introduciendo `/api/v2/telemetria`, sin forzar a los demás recursos (`auth`, `alertas`, etc.) a moverse de versión.

* **Breaking change** (requiere nueva versión del recurso): remover o renombrar un campo, cambiar su tipo, remover un valor de enum ya consumido por el frontend, cambiar la semántica de autenticación.
* **No-breaking** (se aplica in-place en la versión vigente): agregar un campo opcional, agregar un valor de enum nuevo — siempre que el frontend valide de forma tolerante (`safeParse` en Zod, no `parse`).
* **Proceso ante un breaking change:** documentarlo en `CHANGELOG.md` y en `docs/frontend-integration-guide.md`, y coordinar el despliegue con `app-datamaq` antes de retirar la versión anterior del recurso afectado.
