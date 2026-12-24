# Guía Canónica de Integración Frontend: Datamaq Telemetry Platform

> **Destino:** Equipo de Desarrollo Web y Frontend (`app-datamaq` — Vue 3 / Pinia / Tailwind)  
> **Origen:** Equipo Backend & IoT (`datamaq-telemetry`)  
> La forma exacta de cada respuesta está en `/openapi.json` (en producción, solo desde la red interna). Acá está lo que el
> esquema no dice.

---

## 1. Principio Arquitectónico Rector: *Thin Client / Backend SSOT*

Por directiva de arquitectura del ecosistema DataMaq:

1. **La SPA (`app-datamaq`) es una capa de presentación pura:** no realiza cálculos de ingeniería de potencia, fórmulas trigonométricas de compensación, estimaciones tarifarias de multas ni auditorías normativas locales. Su función es renderizar con fidelidad los datos normalizados provistos por el backend.
2. **El Backend (`datamaq-telemetry`) es la Única Fuente de la Verdad (SSOT):** todo análisis electrotécnico, cálculo de compensación de reactiva ($Q_c$), algoritmos de desbalance ($\text{VUR}$ e $\text{IUR}$) y auditoría normativa de red se ejecutan en el backend.

---

## 2. Autenticación, Sesión y Control de Acceso

### 2.1 Mecanismo de Sesión por Cookie HttpOnly
* **Transporte Seguro:** La autenticación principal se basa en una cookie `HttpOnly` (`datamaq_token`) emitida por el backend en `/api/v1/auth/login`. La SPA **no almacena tokens en `localStorage` ni firma tokens**.
* **Configuración de Cookie:** `HttpOnly=True`, `Path=/`, `Max-Age=AUTH_TOKEN_EXPIRA_MINUTOS * 60` (por defecto 120 min / configurable), `SameSite=Strict` por defecto (configurable a `SameSite=Lax` en desarrollo local para soporte cross-port `localhost:5173` ↔ `localhost:8000`).
* **Fallback:** El backend acepta alternativamente el header `Authorization: Bearer <token>` para clientes sin soporte de cookies.

### 2.2 Endpoints de Autenticación

| Endpoint | Método | Acceso | Descripción |
| :--- | :---: | :---: | :--- |
| `/api/v1/auth/login` | `POST` | Público | Autenticación con `{"usuario": "...", "contrasena": "..."}`. Emite cookie y JWT. |
| `/api/v1/auth/logout` | `POST` | Público | Cierre de sesión. Borra la cookie `datamaq_token`. |
| `/api/v1/auth/me` | `GET` | Autenticado | Devuelve la identidad, rol activo y plantas accesibles (ver 2.2.1). |
| `/api/v1/usuarios/{usuario_id}/plantas` | `GET` / `PUT` | `superadmin` | Consulta y reemplaza el conjunto de plantas asignadas a un usuario y su permiso de cambio. |

#### 2.2.1 Plantas accesibles en `GET /api/v1/auth/me`

```json
{
  "usuario": "operador.horno@datamaq.com.ar",
  "rol": "operador",
  "totp_enabled": false,
  "organizacion_id": "cf82b4be-0798-4beb-8978-2a27612d5761",
  "organizacion_nombre": null,
  "plantas": [
    { "id": "c64fd625-…", "nombre": "Planta Principal Alfa", "organizacion_id": "cf82b4be-…", "puede_cambiar": false }
  ],
  "planta_activa_id": "c64fd625-…"
}
```

* `plantas` es la lista exacta que debe ofrecer el selector de Planta; `planta_activa_id` es la primera de esa lista (o `null` si está vacía).
* `puede_cambiar: false` en la planta activa = selector bloqueado para ese usuario.
* Reglas (backend, `PoliticaAccesoPlantasService`): `superadmin` ve todas las plantas, siempre con `puede_cambiar: true`.
  `admin` y `operador` ven solo las plantas que tienen asignadas; sin asignaciones, ninguna.
* `PUT /api/v1/usuarios/{id}/plantas` recibe `{"plantas": [{"planta_id": "...", "puede_cambiar": false}]}` y **reemplaza** el conjunto completo; `{"plantas": []}` lo deja sin plantas. Una `planta_id` que no pertenezca a la organización del usuario responde `404`.

### 2.3 Segundo factor (2FA) y contraseñas

* Con 2FA activo, `POST /auth/login` responde `require_2fa: true` con `mfa_token` y sin sesión. Se completa con
  `POST /auth/2fa/verificar` (`{"mfa_token": "…", "codigo": "…", "recordar_dispositivo": false}`). El código puede ser de
  la aplicación o de respaldo.
* Alta: `POST /auth/2fa/setup` devuelve secreto, QR y códigos de respaldo; `POST /auth/2fa/activar` la confirma.
* `POST /auth/recuperar-contrasena` responde siempre igual, exista o no la cuenta. El enlace vale 15 minutos.
* Cambio de contraseña con código, y el resto de las reglas: [`acceso-y-sesiones.md`](acceso-y-sesiones.md).

### 2.4 Roles

Tres roles: `superadmin`, `admin` y `operador`. Qué puede cada uno, y qué importes llegan en `null`:
[`roles-y-permisos.md`](roles-y-permisos.md). La estructura de planta no se modifica por API: se declara en los datos
maestros.

--- | :---: | :---: | :---: |
| Consultas de Telemetría (`/api/v1/telemetria/*`, `/ws/live`) | ✅ Lectura | ✅ Lectura | ✅ Lectura |
| Consulta de Dispositivos, Plantas, Organizaciones y Planes (`GET`) | ✅ Lectura | ✅ Lectura | ✅ Lectura |
| Alta y Edición de Dispositivos y Metrología (`POST`, `PUT`, `PATCH`) | ❌ 403 Forbidden | ✅ Escritura | ✅ Escritura |
| Gestión de Planes (`POST /api/v1/planes`) | ❌ 403 Forbidden | ✅ Escritura | ✅ Escritura |
| Alta de Plantas y Organizaciones | — | — | **No existe por API**: se declaran en `data/organizaciones.yml` (commit al backend). |
| Consulta de Alertas (`GET /api/v1/alertas`) | ✅ Lectura | ✅ Lectura | ✅ Lectura |
| Resolución de Alertas (`PATCH /api/v1/alertas/{id}/resolver`) | ❌ 403 Forbidden | ✅ Escritura | ✅ Escritura |
| Modificación de Diagrama Unifilar y Layout | — | — | **No existe por API** (los `PUT` respondían 200 sin persistir; eliminados el 2026-09-13). Responden `405`. |
| Purga de Telemetría (`POST /api/v1/system/purge`) | ❌ 403 Forbidden | ❌ 403 Forbidden | ❌ 403 Forbidden (solo `superadmin`; sin `confirmar` simula y no borra) |

---

## 3. Canales de Telemetría: Tiempo Real (WS) vs. Histórico (REST)

```
┌─────────────────────────────────────────────────────────────┐
│                    Canales de Telemetría                    │
├──────────────────────────────┬──────────────────────────────┤
│    Canal A: Tiempo Real      │    Canal B: Histórico REST   │
│    (WebSocket /ws/live)      │    (/api/v1/telemetria/...)     │
├──────────────────────────────┼──────────────────────────────┤
│ • Gauges y velocímetros      │ • Gráficos de tendencias     │
│ • Potencia y FP instantáneo  │ • Curvas de carga (24h, 7d)  │
│ • Latencia < 500 ms          │ • Auditoría de energía (kWh) │
│ • Push continuo del broker   │ • Consultas con downsampling │
└──────────────────────────────┴──────────────────────────────┘
```

### 3.1 Canal en Tiempo Real (`WS /ws/live`)
* **Handshake Autenticado:** Requiere cookie `datamaq_token` o header `Authorization: Bearer`.
* **Alcance:** cada cliente recibe solo los eventos de las plantas que puede ver.
* **Suscripción, ráfaga y códigos de cierre:** [`tiempo-real.md`](tiempo-real.md). Sin mandar `subscribe`, el medidor
  sigue publicando cada 5 minutos.
* **Formato del Mensaje:**
`{"topic": "m/wifi/<UID>/inst", "data": …, "received_at": "…Z"}`. En `inst`, `data` es un `LecturaInstantaneaDTO` (§4.1).

---

## 4. Analítica de Calidad de Energía y Compensación de Reactiva

El backend expone en cada lectura el bloque precalculado `AnaliticaCalidadEnergiaDTO`.

### 4.1 Contratos TypeScript para la SPA

```typescript
export type EstadoFactorPotencia = 'OPTIMO' | 'ADVERTENCIA' | 'PENALIZADO' | 'SIN_DATOS';
export type EstadoTension = 'NORMAL' | 'SUBTENSION' | 'SOBRETENSION' | 'SIN_DATOS';

export interface AnaliticaCalidadEnergiaDTO {
  // Compensación de Reactiva
  requiere_compensacion: boolean;
  potencia_reactiva_a_compensar_kvar: number | null; // Qc calculado (kVAr)
  banco_sugerido_kvar: number | null; // Escalón comercial normalizado estándar (kVAr)
  penalizacion_estimada_ars: number | null; // Recargo mensual estimado en factura ($ ARS)
  recargo_porcentaje: number | null; // % de recargo sobre el cargo de potencia por FP < 0.95

  // Alcance tarifario (D-11, 2026-09-13): cuándo el backend se abstiene de emitir
  // veredicto de reactiva porque la categoría del dispositivo no está alcanzada
  // por el régimen (Programa de Mejora del FP, ENRE). "TARIFA_SIN_CARGO_REACTIVA"
  // es el único valor emitido hoy; en ese caso requiere_compensacion es false y
  // penalizacion_estimada_ars es null. No inferir la exención de fases_con_ti —
  // depende únicamente de categoria_tarifaria/penalizacion_reactiva_aplica del
  // dispositivo (ver §6), que el backend ya resuelve.
  motivo_abstencion: string | null;

  // Ventana de evaluación (D-12, pendiente: hoy siempre 15 e instantáneo salvo
  // que el backend ya haya migrado a ventana integrada)
  ventana_evaluacion_min: number | null;
  vigente_desde: string | null; // ISO 8601 UTC, desde cuándo se sostiene el veredicto
  factor_potencia_integrado: number | null; // FP promedio de la ventana, si aplica

  // Desbalances Normativos (IEC 61000-4-30 / NEMA)
  desbalance_tension_porcentaje: number | null; // VUR %
  desbalance_corriente_porcentaje: number | null; // IUR %

  // Estados Normativos
  estado_fp: EstadoFactorPotencia;
  estado_tension: EstadoTension;
}

export interface MedicionFaseDTO {
  voltage_V: number | null;
  current_A: number | null;
  net_active_power_W: number | null;
  net_reactive_power_VAR: number | null;
  net_apparent_power_VA: number | null;
  power_factor: number | null;
  thd_v_pct?: number | null;
  thd_i_pct?: number | null;
  thd_i_fiable?: boolean | null; // null: no se puede determinar
}

export interface LecturaInstantaneaDTO {
  id?: number | null;
  dispositivo_id: string;
  registrado_en: string; // ISO 8601 UTC
  fase_r: MedicionFaseDTO;
  fase_s: MedicionFaseDTO;
  fase_t: MedicionFaseDTO;
  potencia_activa_total_W: number | null;
  potencia_reactiva_total_VAR: number | null;
  potencia_aparente_total_VA: number | null;
  factor_potencia_total: number | null;
  desbalance_tension_porcentaje: number | null;
  corriente_neutro_estimada_A: number | null;
  voltage_linea_V: number | null;
  tension_neutro_estimada_V: number | null;
  thd_v_promedio_pct: number | null;
  thd_i_total_pct: number | null;
  nivel_tension: 'BT' | 'MT' | null;
  tension_nominal_V: number | null;
  tension_nominal_fase_V: number | null;
  magnitud_tension_canonica: 'FASE' | 'LINEA' | null;
  analitica?: AnaliticaCalidadEnergiaDTO | null;
}

export interface TelemetriaLatestResponseDTO {
  device_id: string;
  instantanea: LecturaInstantaneaDTO | null;
  energia: AcumuladoEnergiaDTO | null;
  analitica?: AnaliticaCalidadEnergiaDTO | null;
}
```

**Cuándo el backend no opina.** `null` es «sin dato», nunca cero.

* `SIN_DATOS`: no hubo medición. Mostrarlo neutro, ni verde ni rojo.
* `desbalance_corriente_porcentaje` es `null` con menos de 5 A de promedio.
* La reactiva a compensar, el banco sugerido y la penalización son `null` con menos de 500 W.
* La potencia aparente es `V · I`, no `√(P² + Q²)`: incluye la distorsión.
* Los enums pueden crecer: validarlos con `safeParse`, no con `parse`.
* Las fechas llevan zona horaria. No corregirlas en la app.

### 4.2 Endpoint `GET /api/v1/telemetria/latest/{device_id}`
* `{device_id}` acepta polimórficamente UUID (`725dfb4c-...`) o dirección MAC (`D48C49005301` / `d4:8c:49:00:53:01`).
* **Ejemplo de Respuesta JSON:**
```json
{
  "device_id": "725dfb4c-2610-4405-878a-d718b4f428a4",
  "instantanea": {
    "potencia_activa_total_W": 99600.0,
    "factor_potencia_total": 0.82,
    "desbalance_tension_porcentaje": 0.45,
    "corriente_neutro_estimada_A": 3.12,
    "voltage_linea_V": 382.04,
    "tension_neutro_estimada_V": 1.25,
    "nivel_tension": "BT",
    "tension_nominal_V": 380.0,
    "tension_nominal_fase_V": 219.4,
    "magnitud_tension_canonica": "FASE",
    "analitica": {
      "requiere_compensacion": true,
      "potencia_reactiva_a_compensar_kvar": 40.48,
      "banco_sugerido_kvar": 50.0,
      "penalizacion_estimada_ars": 1098487.80,
      "desbalance_tension_porcentaje": 0.45,
      "desbalance_corriente_porcentaje": 1.48,
      "estado_fp": "PENALIZADO",
      "estado_tension": "NORMAL"
    }
  },
  "energia": {
    "net_active_energy_kwh": 48293.12,
    "net_reactive_energy_kvarh": 32104.55
  },
  "analitica": {
    "requiere_compensacion": true,
    "potencia_reactiva_a_compensar_kvar": 40.48,
    "banco_sugerido_kvar": 50.0,
    "penalizacion_estimada_ars": 1098487.80,
    "desbalance_tension_porcentaje": 0.45,
    "desbalance_corriente_porcentaje": 1.48,
    "estado_fp": "PENALIZADO",
    "estado_tension": "NORMAL"
  }
}
```

### 4.3 Endpoint Histórico `GET /api/v1/telemetria/instantaneous/{device_id}`
* **Query Parameters:**
  * `limit`: Entero (1 a 5000, default `500`).
  * `hours`: Entero (1 a 720, ej: `2`, `24`, `168`).
  * `granularity`: Remuestreo inteligente (`auto`, `raw`, `1m`, `5m`, `15m`, `1h`). Sin PRO el
    intervalo mínimo es 3600 s: cualquier granularidad menor sale en buckets de 1 h.
  * `hasta`: ISO 8601 UTC, opcional. La ventana es `[hasta - hours, hasta]`; sin valor, termina
    ahora. Una ventana entera anterior al corte de retención devuelve `[]` (no es un error).
* **Headers de respuesta** (el body sigue siendo la lista de lecturas; CORS los expone, se leen con
  `response.headers['x-…']` porque axios normaliza a minúsculas):
  * `X-Datos-Desde`: fecha más antigua consultable (corte de retención del plan), ISO 8601 UTC con
    `Z`. Sirve para deshabilitar ◀ y para titular el período real.
  * `X-Potencia-Referencia-W`: potencia de referencia para fijar el eje Y, en W con un decimal
    (ej. `301913.3`). Es el **P99 de `potencia_activa_total_W` de los últimos 30 días** (acotado
    por la retención), sobre la misma serie que dibuja el gráfico. **No depende de `hours` ni de
    `hasta`**: es la misma para toda ventana, y eso es lo que mantiene fija la escala al navegar.
    **Se omite** si hay menos de 24 horas con datos (medidor recién instalado) o si el cálculo
    falla: en ese caso, escalar como antes, con el máximo visible. Regla sugerida (decisión D4 del
    repo padre): techo = `redondearMaximoLimpio(max(referencia, máximo visible))`. El backend lo
    cachea 15 min.

### 4.4 Endpoint de Energía `GET /api/v1/telemetria/energy/{device_id}`
* **Query Parameters:** `limit` (≤ 1000, solo `raw`), `days`, `granularity` (`raw`, `day`, `month`),
  `timezone` (IANA, default `America/Argentina/Buenos_Aires`).
* **Header de respuesta `X-Datos-Desde`:** igual que en §4.3. `days` se acota al corte de
  retención **sin aviso en el body** (sin PRO, `days=30` devuelve 7 días): usar este header para
  titular el período real en lugar de "últimos 30 días" fijo.

### 4.5 Histórico de Nodo `GET /api/v1/plantas/{planta_id}/unifilar/nodos/{nodo_id}/resumen/historico`
* **Query Parameters:** `hours` (1 a 720, default `24`), `granularity` (default `5m`), `hasta`
  (igual que en §4.3).
* **Body:** lista de `PuntoPotenciaNodoUnifilarDTO`, la suma por bucket de los medidores frontera
  del nodo.
* **Headers de respuesta:**
  * `X-Datos-Desde`: el corte **más reciente** entre los medidores frontera (desde ahí están
    todos). Los puntos anteriores no se devuelven. Se omite si el nodo no tiene medidores.
  * `X-Potencia-Referencia-W`: P99 de la **serie sumada** en los últimos 30 días, no la suma de
    los P99 de cada medidor (los picos no son simultáneos y esa suma sobreestima). Mismas reglas
    de omisión y caché que en §4.3.

---

## 5. Gestión de Incidentes y Alertas Normativas

### 5.1 Listar Alertas
* **Endpoint:** `GET /api/v1/alertas?device_id={id}&solo_abiertas={bool}&severidad={WARNING|CRITICAL}&limit=100`

### 5.2 Resolver Alerta
* **Endpoint:** `PATCH /api/v1/alertas/{alerta_id}/resolver` (o `POST`)
* **Body Opcional:**
```json
{
  "observaciones": "Se procedió a balancear cargas en la fase S del TGBT."
}
```

### 5.3 Tipos de Alertas de Red
* `BAJA_TENSION` ($V < 198\text{V}$) y `SOBRETENSION` ($V > 242\text{V}$).
* `DESBALANCE_TENSION` ($\text{VUR} > 2.0\%$).
* `BAJO_FACTOR_POTENCIA` ($\text{FP} < 0.95$).
* `TI_INVERTIDO` (Detección de potencia negativa con corriente activa).
* `ALTO_THD_TENSION_WARNING` ($>5\%$) y `ALTO_THD_TENSION_CRITICAL` ($>8\%$).
* `ALTO_THD_CORRIENTE` ($>20\%$).
* `RIESGO_RESONANCIA_CAPACITORES`.

---

## 6. Configuración de Metrología y Dispositivos (2-TI)

Para editar parámetros de instalación de un medidor en campo:

* **Endpoint:** `PATCH /api/v1/dispositivos/{device_id}` (o `PUT`)
* **Payload:**
```json
{
  "nombre": "Tablero General TGBT Nave 1",
  "ubicacion_tag": "Sala de Transformadores",
  "numero_serie": "377",
  "tipo_instalacion": "3P4W",
  "fases_con_ti": "R,S,T",
  "planta_id": "8f5a1e2b-...",
  "categoria_tarifaria": "T1-R",
  "penalizacion_reactiva_aplica": false
}
```
* **Opciones de `fases_con_ti`:** `"R,S,T"` (Trifásico 4 hilos), `"S,T"` o `"R,T"` (Método Aron / 2-TI).
* **Precedencia del YAML (desde 2026-09-13).** `ubicacion_tag`, `tipo_instalacion` y `fases_con_ti` son datos de puesta en servicio; `categoria_tarifaria` y `penalizacion_reactiva_aplica` son del contrato con la distribuidora (viven en la `acometida` del unifilar, no en el medidor). Cuando el backend los tiene declarados en `data/organizaciones.yml` para ese medidor, **lo que devuelve `GET` es el valor del YAML** y un `PATCH` que intente escribirlos responde **`422 {"detail": "Gestionado por YAML: …"}`** — nunca un 200 sin efecto. Un `PATCH` que solo toca otros campos (`nombre`, `numero_serie`, `esta_activo`, `planta_id`) sigue funcionando. Hoy ningún medidor tiene esos campos declarados, así que el comportamiento es idéntico al anterior; avisaremos cuando se carguen.
* **`categoria_tarifaria`** (`T1-R | T1-G | T2 | T3`, default `"T2"`) y **`penalizacion_reactiva_aplica`**
  (`boolean`, default `true`) — desde 2026-09-13 son columnas reales persistidas (antes de esa
  fecha existían en el contrato pero el `PATCH` era un no-op silencioso: nunca se guardaban).
  Determinan `analitica.motivo_abstencion` en el bloque de §4 — `"T1-R"` o `"RESIDENCIAL"` en la
  categoría, o `penalizacion_reactiva_aplica: false` explícito, hacen que el backend se abstenga
  del veredicto de reactiva (`"TARIFA_SIN_CARGO_REACTIVA"`). **No es automático por ser
  monofásico:** un `"T1-G"` (comercio, consorcio) monofásico con medición de reactiva sigue
  alcanzado por el cargo — hay que declarar la categoría real, no inferirla de `fases_con_ti`.

---

## 7. Diagrama Unifilar y Layout 2D de Planta

Endpoints para persistencia y renderizado dinámico de la infraestructura de planta:

* `GET /api/v1/planta/unifilar?planta_id=...` (o `GET /api/v1/plantas/{planta_id}/unifilar`): Árbol jerárquico de tableros y medidores.
  * `tipo` es un vocabulario cerrado: `acometida | transformador | tgbt | seccional | carga`. Un `PUT` con otro valor responde `422`.
  * Jerarquía real de las plantas industriales (declarada en `data/organizaciones.yml`): `acometida` MT (virtual, 13,2 kV) → `transformador` (virtual) → `tgbt` (**Tablero General de Baja Tensión**, 380 V, con `device_id`). El medidor se declara en el TGBT porque es lo que físicamente se mide; los nodos virtuales (`es_virtual: true`, `device_id: null`) suman los medidores frontera aguas abajo.
  * El unifilar es un árbol distinto del layout: `parent_id` siempre apunta a otro nodo del unifilar, nunca a una zona (`area-*`) del layout 2D.
  * `nombre_maquina` (`string | null`): nombre de la máquina asociada 1:1 al medidor del nodo (`machines.device_id` es `UNIQUE`), para mostrarla en lugar del nombre del medidor cuando exista. "Máquina" no es un nivel adicional del árbol.
* **La estructura de planta es solo lectura por API.** Organizaciones, plantas, zonas, layout y unifilar se declaran en `data/organizaciones.yml` del backend (modelo ISA-95 versionado en git) y cambian por commit, no por request. `POST /organizaciones`, `POST /plantas`, `PUT …/unifilar` y `PUT …/layout` se eliminaron el 2026-09-13: nunca persistieron (respondían 200 contra un repositorio de solo lectura). Un `PUT`/`POST` a esas rutas responde `405`.
* `GET /api/v1/planta/layout?planta_id=...`: Zonas de planta y ubicación porcentual (`pos_x_pct`, `pos_y_pct`) de los tableros sobre el plano SVG.

---

## 8. Módulo de Disponibilidad y Segmentación Modal de Potencia

### 8.1 Histograma de Potencia y Partición Modal

Permite a la SPA visualizar la distribución histórica de potencia de una máquina, sus regímenes de operación identificados algorítmicamente (standby, marcha baja, marcha plena) y el umbral sugerido marcha/parada.

* **Endpoint:** `GET /api/v1/disponibilidad/maquinas/{maquina_id}/histograma?dias={1..90}`
* **Query Params:** `dias` (opcional, por defecto `7`, rango 1 a 90).

> [!WARNING]
> **Contrato de Bins de Ancho Variable (Escala Logarítmica en Potencia):**
> * El array `bordes_bins_w` contiene exactamente $n+1$ bordes para $n$ elementos en `frecuencias`.
> * Debido al binning en escala logarítmica, **los bins tienen ancho variable en Watts** (angostos en baja potencia para resolver standby, anchos en alta potencia para marcha).
> * La SPA **no debe asumir espaciado uniforme** en el eje X (no asumir `ancho = bordes[1] - bordes[0]`). Cada barra $i$ se extiende desde `bordes_bins_w[i]` hasta `bordes_bins_w[i+1]`.

#### Payload de Respuesta (`HistogramaPotenciaResponseDTO`):
```json
{
  "dispositivo_id": "dev-cnc-01",
  "dias_analizados": 7,
  "cantidad_lecturas": 2016,
  "bordes_bins_w": [18.5, 22.1, 26.4, "...", 3250.0],
  "frecuencias": [45, 120, 310, "...", 12],
  "umbral_sugerido_w": 145.5,
  "escala": "logaritmica",
  "epsilon_w": 0.05,
  "lecturas_truncadas": false,
  "lecturas_descartadas": 2,
  "regimenes": [
    {
      "indice": 0,
      "potencia_tipica_w": 28.5,
      "limite_inferior_w": 18.5,
      "limite_superior_w": 145.5,
      "masa": 0.625,
      "mediana_w": 28.2,
      "mad_w": 3.1,
      "persistencia": 1.0,
      "variacion_mediana_w_s": 0.012,
      "naturaleza": "ESTABLE"
    },
    {
      "indice": 1,
      "potencia_tipica_w": 2150.0,
      "limite_inferior_w": 145.5,
      "limite_superior_w": 3250.0,
      "masa": 0.375,
      "mediana_w": 2140.0,
      "mad_w": 65.4,
      "persistencia": 0.85,
      "variacion_mediana_w_s": 0.045,
      "naturaleza": "ESTABLE"
    }
  ],
  "diagnostico_modal": {
    "num_modas_estable": 2,
    "fraccion_ventanas_consistentes": 0.875,
    "es_multimodal_confiable": true
  },
  "diagnostico_estacionariedad": {
    "num_subventanas": 4,
    "desplazamiento_maximo_w": 15.2,
    "desplazamiento_maximo_relativo": 0.007,
    "es_estacionario": true
  }
}
```

* **`naturaleza` de un régimen:**
  * `"ESTABLE"`: La tasa $|\Delta P|/\Delta t$ es baja comparada con el ancho de banda del régimen (la máquina permanece operando allí).
  * `"TRANSITORIO"`: Tasa alta de variación (la máquina cruza rápidamente esa banda).
  * `"INDETERMINADO"`: Cadencia insuficiente (ej. 5 minutos estándar) o falta de lecturas temporales para sostener la clasificación con respaldo metrológico.

### 8.2 Gestión de Máquinas y Disponibilidad

* `GET /api/v1/disponibilidad/maquinas`: Listar máquinas registradas con su estado de calibración y umbrales.
* `POST /api/v1/disponibilidad/maquinas`: Registrar máquina vinculada a un `dispositivo_id`.
* `PATCH /api/v1/disponibilidad/maquinas/{id}`: Actualizar nombre, umbral manual (`umbral_marcha_w`), o ventana de persistencia anti-transitorios (`ventana_persistencia_lecturas`, `ventana_persistencia_segundos`).
* `GET /api/v1/disponibilidad/maquinas/{id}/eventos?limite=100`: Listar eventos históricos de marcha/parada.
* `POST /api/v1/disponibilidad/eventos/{id}/corregir`: Corrección humana de estado (`{"tipo_parada": "PROGRAMADA", "comentario": "..."}`).
* `POST /api/v1/disponibilidad/paradas-programadas`: Carga de paradas programadas de mantenimiento (`{"maquina_id": "...", "inicio_at": "...", "fin_at": "...", "motivo": "..."}`).

