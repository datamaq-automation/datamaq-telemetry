# Registros FR-15 y FR-17 del SGC por API

**Issue:** datamaq-automation/0-datamaq-orquestador#260 (etapa E1, ampliada a FR-17) · **Fecha:** 2026-12-22 · **Estado:** implementada

## 1. Objetivo y contexto

Que el dueño cree, complete, libere y consulte los registros de puesta en marcha del Automate (FR-15) y del SmartPlus
(FR-17) desde la API, solo como superadmin. El lugar oficial de estos registros es la base de telemetry y las fotos van
a Google Drive (decisión del dueño, 2026-12-11). Uso: `docs/registros-sgc.md`.

**Fuera de alcance:** pantallas, FR-16, no conformidades, autocompletado desde la telemetría y vista del cliente.

## 2. Diseño

- **Plantillas:** `src/domain/sgc/plantillas_registros.py` transcribe FR-15 v0.4 y FR-17 v0.7. Cada registro guarda la
  versión con la que se creó y se valida siempre con ella. Un cambio de plantilla se agrega como versión nueva.
- **Tabla `sgc_registros`** (migración `a3b4c5d6e7f8`, solo expansión). Un índice único impide dos reemplazos del mismo
  registro.
- **Estados:** `BORRADOR` → `LIBERADO` o `NO_LIBERADO`. Los dos últimos son finales. No existe ruta de borrado.
- **Huella:** al cerrar se guarda el SHA-256 del contenido. Cada lectura la recalcula (`integridad_verificada`).
- **Auditoría:** el evento (`audit_logs`, categoría `SGC`) y la escritura van en la misma transacción: si falla uno, no
  queda ninguno. Guarda qué campos cambiaron, no sus valores.

## 3. Decisiones técnicas

| Decisión | Motivo | Descartado |
|---|---|---|
| Acceso con `POLITICA_SUPERADMIN & SinTokenPAT()` | `POLITICA_SUPERADMIN` sola deja pasar los PAT | Cambiar `POLITICA_SUPERADMIN`: afectaría rutas ajenas a esta tarea |
| Corregir la detección de PAT en `ContextoAcceso` | Leía `token_type` y `pat_id`, pero los claims reales traen `tipo: pat`: `SinTokenPAT()` no rechazaba ninguno, tampoco en la escritura del SGE | Chequear el claim solo en este router: dejaba el hueco en el SGE |
| Para liberar se exigen las casillas y los datos de la plantilla | Una casilla sin su dato (quién, cuándo) no es evidencia | Exigir solo las casillas |
| Son opcionales la recepción, las NC, el retiro del alta, la captura y la conexión anterior | La recepción puede quedar pendiente (decisión del 2026-12-11); la captura dura 72 h; el resto solo aplica a veces | Bloquear la liberación por ellos |
| `online_por_wifi` se informa, pero `false` no bloquea | PR-15, paso 9 | Exigirlo en `true` |
| El ±1 % vale también tras el reinicio; las 500 unidades, no | La tolerancia encabeza toda la tabla de FR-15; la muestra mínima es de la fila «Producción» | No controlar esa fila: se liberaría un equipo que duplica el conteo |
| Inicio y fin del conteo son fecha y hora | El incremento (B) ya es un campo propio | Lecturas del acumulador |
| El umbral de FR-17 tiene que coincidir con la fórmula, con 1 W de margen por redondeo | PR-16 lo define por esa fórmula | Aceptar cualquier valor |
| «Aceptable» exige patrón, comparaciones completas y diferencias dentro de la suma de exactitudes; «no aceptable» bloquea | PR-16, validación de la medición | Confiar solo en el resultado declarado |
| El reemplazo copia los datos del original | Corregir un dato no obliga a recargar unos cincuenta campos | Borrador vacío |
| `GET /plantillas/{tipo}` publica los campos | `datos` es un objeto libre en OpenAPI: sin esto no hay forma de conocerlos | Un DTO por plantilla y versión |
| Sin clave foránea a `devices` | Igual que las demás tablas del SGC: el registro sobrevive al equipo | `RESTRICT`: impediría borrar equipos |
| Los textos que parecen contener una clave se rechazan | «No anotar claves» (FR-15 y FR-17) | Solo advertirlo; el filtro ayuda, pero no detecta todo |

## 4. Pendientes

- **Inmutabilidad en la base:** la garantiza la aplicación y la huella delata un cambio directo. Impedirlo en MySQL (con
  triggers o permisos) queda para otra tarea, porque toca producción.
- **Recepción posterior al cierre:** si el cliente responde después de liberar, se carga con un reemplazo.
- **Plantillas en borrador:** FR-15 y FR-17 siguen en `BORRADOR` en `datamaq-sgc`. Al cambiar, se agrega la versión acá.
- **Pantalla** en `app-datamaq` (E4 de la #260).

## 5. Verificación

`tests/unit/test_sgc_registros_dominio.py` y `tests/integration/test_sgc_registros_api.py` (JWT, PAT y OAuth contra
todas las rutas; huella en MySQL). El ciclo de la migración lo cubre `tests/integration/test_migraciones_mysql.py`.
