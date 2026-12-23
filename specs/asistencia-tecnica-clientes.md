# Spec: asistencia técnica a clientes en el backend

> **Estado:** contrato confirmado por el padre (2026-12-23), en implementación · **Fecha:** 2026-12-23 · **Issue:** `datamaq-automation/0-datamaq-orquestador#321`
> **Decisión:** `decisions/2026-12-23_asistencia-tecnica-a-clientes-en-la-app.md` (repo padre)

## 1. Objetivo y Contexto
Diagnosticar con reglas propias y registrar casos de clientes, en un contexto `asistencia` nuevo, sin IA ni terceros. No se
reutiliza nada de `www-datamaq`.

**Verificado en `develop` (`e297b4bd`):**
- `/asistente/preguntar` filtra por organización y no por plantas: con una sola planta asignada, un operador recibe el
  conteo de equipos de toda la organización.
- `Settings` no declara `GROQ_API_KEY` y usa `extra="ignore"`: el adaptador siempre recibe `None` y no llama a Groq, aunque
  la variable estuviera cargada en el servidor.
- El correo saliente está implementado (`SmtpEmailService`) para recuperar o cambiar la contraseña y para alertas internas.
- El paso a OFFLINE usa `DISPOSITIVO_OFFLINE_TIMEOUT_S` (900 s). El diagnóstico lee el estado guardado; no lo recalcula.

### Contrato HTTP
Fechas en ISO 8601 UTC. Sin importes en ninguna respuesta.

| Ruta | Quién | Respuesta |
|---|---|---|
| `POST /api/v1/asistencia/diagnosticos` | Quien ve la planta | 200 `Diagnostico`. No guarda nada |
| `POST /api/v1/asistencia/casos` | Quien ve la planta, con sesión propia | 201 `Caso`; 200 con el mismo caso si se repite `clave_envio` |
| `GET /api/v1/asistencia/casos?estado=&planta_id=&limite=` | Quien ve la planta; `superadmin`, todos | 200 `CasoResumen[]`, el más nuevo primero. `limite` 50, máximo 200 |
| `GET /api/v1/asistencia/casos/{id}` | Igual | 200 `Caso` |
| `PATCH /api/v1/asistencia/casos/{id}` | `superadmin` | `{estado}` → 200 `Caso` |

- **Pedido de diagnóstico:** `{planta_id, motivo, dispositivo_id?}`. Sin `dispositivo_id` se revisan todos los de la planta.
- **Pedido de caso:** lo mismo más `descripcion` (1 a 2000 caracteres) y `clave_envio` (UUID que genera la app por formulario).
- **`Diagnostico`:** `{hallazgos: Hallazgo[], sugerencia, evaluado_en}`.
- **`Hallazgo`:** `{codigo, nivel, texto, dispositivo_id: string|null, dispositivo_nombre: string|null, medido_en: string|null}`.
  `nivel`: `ok`, `informativo`, `atencion`, `problema`, `sin_dato`. `codigo` es estable, para que la app no dependa del texto.
- **`CasoResumen`:** `{id, planta_id, planta_nombre, dispositivo_id: string|null, dispositivo_nombre: string|null, motivo, estado,
  creado_en, actualizado_en, creado_por_mi}`.
- **`Caso`:** `CasoResumen` más `{descripcion, diagnostico, creado_por: string|null}`. `creado_por` es un correo: solo lo recibe
  `superadmin`; para el resto es `null`.
- **Motivos:** `sin_datos`, `medicion_dudosa`, `alarma`, `uso_de_la_app`, `otro`. **Estados:** `abierto`, `en_curso`, `resuelto`;
  se puede reabrir.

| Error | Cuándo |
|---|---|
| 401 | Sin sesión |
| 403 `forbidden` | `PATCH` sin ser `superadmin`; alta con PAT u OAuth |
| 404 `planta_no_encontrada`, `dispositivo_no_encontrado`, `caso_no_encontrado` | No existe o es ajeno: misma respuesta |
| 409 `clave_envio_reutilizada` | Misma clave del mismo usuario con otros datos |
| 422 | Motivo, estado, descripción o clave inválidos |
| 429 `limite_de_casos`, con `Retry-After` | Más de 5 casos por usuario en una hora. Repetir una clave no cuenta |

**Qué revisa cada motivo**

| Motivo | Hallazgos |
|---|---|
| `sin_datos` | Estado guardado de cada equipo y hora de su último dato |
| `medicion_dudosa` | Lo anterior, más tensión, corriente, potencia y factor de potencia de la última lectura, con su hora. No afirma que el medidor falla |
| `alarma` | Alarmas abiertas de la planta o del equipo, con su última detección. También los equipos sin datos al día, porque sin datos no se detectan alarmas nuevas |
| `uso_de_la_app`, `otro` | Ninguno: solo la sugerencia |

**Reglas del estado del equipo**
- ONLINE con el último dato más viejo que `DISPOSITIVO_OFFLINE_TIMEOUT_S`: `atencion`, con esa hora. Nunca `ok`.
- Equipo inactivo (`esta_activo=false`): el hallazgo lo aclara, porque no se espera que informe. Vale en todos los motivos que
  lo nombran.
- Sin ningún dato registrado: `sin_dato`.
- Los valores de una lectura reciente son `informativo`: se muestran sin decir si son correctos. `ok` queda para lo comprobado,
  como que el equipo envía datos.

**Códigos de hallazgo:** `equipo_con_datos`, `equipo_sin_senal`, `equipo_dato_atrasado`, `equipo_medicion_atrasada`,
`equipo_inactivo`, `equipo_sin_registros`, `lectura_reciente`, `lectura_atrasada`, `lectura_sin_valores`, `alarma_abierta`,
`sin_alarmas_abiertas`, `planta_sin_equipos`. Pueden sumarse otros: la app muestra `texto` y `nivel` aunque no conozca el código.

**Seguridad eléctrica:** ninguna sugerencia puede llevar al cliente a abrir un tablero. `sin_datos` y `medicion_dudosa` lo advierten
de forma expresa.

**Más adelante:** las respuestas dentro del caso serían campos y rutas nuevos, sin romper este contrato. No se construyen acá.

**`POST /asistente/preguntar`** conserva su forma, que la app publicada valida: texto fijo que deriva al «Soporte Técnico
WhatsApp» del menú, que ya existe (la pantalla nueva puede publicarse después),
`consentimiento_requerido=false`, `enviado_a_groq=false`. No lee datos ni guarda la pregunta. Como ya no muestra datos de la planta,
deja de exigir `costos:leer`: si no, el técnico recibiría 403 con el bloqueo encendido.

## 2. Dominio & Puertos
- `src/domain/asistencia/`: `MotivoAsistencia`, `EstadoCaso`, `NivelHallazgo`, `Hallazgo`, `Diagnostico`, `CasoAsistencia`; reglas puras
  en `services.py`; excepciones propias.
- Puertos: `RepositorioCasosPort` y `AvisoCasoPort`. Equipos, lecturas y alarmas se leen con los puertos de `telemetria`.
- Tabla `asistencia_casos` (solo expansión): único `(usuario_id, clave_envio)`, índices por planta y fecha y por estado, diagnóstico en
  JSON y resultado del aviso (`enviado`, `fallido`, `sin_configurar`, `pendiente`).

## 3. Casos de Uso & DTOs
- `DiagnosticarUseCase`, `CrearCasoUseCase` (recalcula el diagnóstico), `ConsultarCasosUseCase`, `CambiarEstadoCasoUseCase`.
- **Límite de altas:** se cuenta en la base, así sobrevive a un reinicio.
- **Aviso:** sale después de responder, para que un correo lento no demore el alta. Destino en
  `ASISTENCIA_EMAIL_DESTINATARIOS` (vacía por defecto). Lleva planta, motivo y enlace a `FRONTEND_URL` + `/asistencia/casos/{id}`.
- **Staging:** el refresco anonimiza descripción, nombre del equipo y diagnóstico de los casos
  (`scripts/sql/anonimizar_staging_asistencia.sql`), solo si la copia de producción ya tiene la tabla.
- **Auditoría:** alta, cambio de estado y lecturas de `superadmin`. La descripción no va a logs, auditoría ni correo.

## 4. Matriz de Pruebas
- Planta sin asignar, ajena e inexistente: 404 en diagnóstico, alta y detalle; ausente del listado. Equipo de otra planta: 404.
- ONLINE con dato viejo: `atencion`, no `ok`. Equipo inactivo: aclarado.
- Equipo sin señal con la hora de su último dato; equipo que nunca informó: `sin_dato`.
- Doble envío, también simultáneo: un caso y un aviso. El diagnóstico que mande el navegador se ignora.
- Correo sin configurar o caído: el caso se guarda. Correo y logs sin mediciones ni descripción.
- `PATCH` por rol, límite de altas, PAT y OAuth. Migración `upgrade → downgrade → upgrade`.
- `/asistente/preguntar`: válida para la app publicada, sin leer datos, con el bloqueo encendido y apagado.

## 5. Commits
1. PR 1: `/asistente/preguntar` fijo y retiro de Groq. Cierra el filtrado por plantas sin esperar a la app.
2. PR 2: dominio, reglas y `POST /diagnosticos`.
3. PR 3: migración, casos, límite y aviso por correo.

No se borran tablas ni datos del asistente anterior.
