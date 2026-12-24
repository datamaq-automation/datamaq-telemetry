# Registros del SGC: guía de uso de la API

Para crear, completar y liberar los registros de puesta en marcha FR-15 (Automate) y FR-17 (SmartPlus).
Pendientes: `0-datamaq-orquestador#260`. Versiones vigentes: FR-15 0.11 y FR-17 0.17.

**Acceso:** solo superadmin con su sesión. Un operador, un cliente OAuth o un PAT reciben 403.

## Rutas

Todas empiezan con `/api/v1/sgc/registros`.

| Método y ruta | Para qué |
|---|---|
| `GET /plantillas/{tipo}` | Ver los campos, su tipo y qué se exige para liberar |
| `POST /` (sin la barra final) | Crear un borrador, completo o no |
| `GET /` (sin la barra final) | Listar. Filtros: `tipo`, `estado`, `planta_id`, `dispositivo_id`, `limite`, `offset` |
| `GET /{id}` | Ver un registro |
| `PATCH /{id}` | Cambiar campos de un borrador; `null` borra el campo |
| `POST /{id}/liberar` | Cerrar como LIBERADO |
| `POST /{id}/no-liberar` | Cerrar como NO_LIBERADO, con motivo |
| `POST /{id}/reemplazos` | Corregir un registro cerrado con un borrador nuevo |

## Ejemplo

```bash
API=https://api.example/api/v1/sgc/registros
AUTH="Authorization: Bearer $TOKEN"

# 1. Crear el borrador
curl -X POST "$API" -H "$AUTH" -H 'Content-Type: application/json' -d '{
  "tipo": "FR-15", "planta_id": "planta-ejemplo", "dispositivo_id": "dispositivo-ejemplo",
  "datos": {"trabajo": "Puesta en marcha", "fecha_trabajo": "2026-12-22"}
}'

# 2. Completar por partes, en planta
curl -X PATCH "$API/$ID" -H "$AUTH" -H 'Content-Type: application/json' -d '{
  "datos": {
    "conteo_inicio": "2026-12-22T10:00:00-03:00", "conteo_fin": "2026-12-22T11:00:00-03:00",
    "conteo_a": 500, "conteo_b": 503,
    "fotos_url": "https://drive.google.com/drive/folders/ejemplo"
  }
}'

# 3. Liberar
curl -X POST "$API/$ID/liberar" -H "$AUTH"
```

Si falta algo, la respuesta es 422 con la lista completa y el registro sigue en borrador:

```json
{"detail": {"codigo": "registro_incompleto", "mensaje": "El registro no cumple lo que exige la plantilla para liberar.",
  "problemas": [{"campo": "hora_correcta", "etiqueta": "Hora correcta", "motivo": "falta completar"}]}}
```

## Reglas

- **FR-15:** el conteo independiente (A) tiene que ser de 500 unidades o más, y |B - A| / A de 1 % o menos.
- **ONLINE antes de retirarse:** dos datos seguidos separados por 10 minutos o menos, y el segundo de no más de 10
  minutos antes de la verificación. Se controlan las tres horas.
- **FR-15:** el desvío de la hora es de 5 segundos o menos. El respaldo por WiFi puede faltar, pero si se declara, las dos
  horas tienen que respaldarlo (5 minutos o menos).
- **FR-17:** la polaridad de los TI en `no` y 3 reconexiones o más bloquean. `negativa_explicada` no bloquea, pero
  exige la causa y quién la comprobó; solo en ese caso `p_detenida_w` y `p_andando_w` admiten valores negativos.
- **FR-17, secuencia de fases:** `pendiente` no bloquea. Con `no` solo se libera si la comparación con el tablero es
  `igual`, cada tensión corresponde al TI de su fase y se informó al cliente (a quién y cuándo).
- **Un registro cerrado no se edita ni se borra** (409). Para corregirlo, o para cargar una recepción que llegó después,
  se crea un reemplazo: copia los datos y vuelve a pasar por la liberación.
- **`recepcion_pendiente`** pasa a `false` con puesto, nombre y fecha de quien recibió, o con la fecha de su respuesta al
  correo.
- **`integridad_verificada: false`** significa que el contenido guardado no coincide con la huella del cierre: alguien lo
  cambió por fuera de la API.
- **Nunca anotar claves.** Del diagrama van solo el lugar del respaldo y su huella SHA-256.
- Las fechas van como `AAAA-MM-DD`; las fechas con hora llevan zona horaria.

## Diseño

- **Plantillas:** `src/domain/sgc/plantillas_registros.py` transcribe FR-15 0.4 y 0.11, y FR-17 0.7 y 0.17. Cada registro guarda la
  versión con la que se creó y se valida siempre con ella. Un cambio de plantilla se agrega como versión nueva. Si un
  campo cambia de significado lleva otra clave, para que un reemplazo no arrastre lo verificado con el criterio anterior.
- **Tabla `sgc_registros`** (migración `a3b4c5d6e7f8`, solo expansión). Un índice único impide dos reemplazos del mismo
  registro.
- **Estados:** `BORRADOR` → `LIBERADO` o `NO_LIBERADO`. Los dos últimos son finales. No existe ruta de borrado.
- **Huella:** al cerrar se guarda el SHA-256 del contenido. Cada lectura la recalcula (`integridad_verificada`).
- **Auditoría:** el evento (`audit_logs`, categoría `SGC`) y la escritura van en la misma transacción: si falla uno, no
  queda ninguno. Guarda qué campos cambiaron, no sus valores.

## Por qué es así

| Decisión | Motivo | Descartado |
|---|---|---|
| Acceso con `POLITICA_SUPERADMIN & SinTokenPAT()` | `POLITICA_SUPERADMIN` sola deja pasar los PAT | Cambiar `POLITICA_SUPERADMIN`: afectaría rutas ajenas a esta tarea |
| Corregir la detección de PAT en `ContextoAcceso` | Leía `token_type` y `pat_id`, pero los claims reales traen `tipo: pat`: `SinTokenPAT()` no rechazaba ninguno, tampoco en la escritura del SGE | Chequear el claim solo en este router: dejaba el hueco en el SGE |
| Para liberar se exigen las casillas y los datos de la plantilla | Una casilla sin su dato (quién, cuándo) no es evidencia | Exigir solo las casillas |
| Son opcionales la recepción, las NC, el retiro del alta, la captura y la conexión anterior | La recepción puede quedar pendiente (decisión del 2026-12-11); la captura dura 72 h; el resto solo aplica a veces | Bloquear la liberación por ellos |
| `wifi_dato_posterior` y `red_probada_wifi` se informan, pero `false` no bloquea | PR-15, paso 9 | Exigirlo en `true` |
| El ±1 % vale también tras el reinicio; las 500 unidades, no | La tolerancia encabeza toda la tabla de FR-15; la muestra mínima es de la fila «Producción» | No controlar esa fila: se liberaría un equipo que duplica el conteo |
| Inicio y fin del conteo son fecha y hora | El incremento (B) ya es un campo propio | Lecturas del acumulador |
| El umbral de FR-17 tiene que coincidir con la fórmula, con 1 W de margen por redondeo | PR-16 lo define por esa fórmula | Aceptar cualquier valor |
| «Aceptable» exige patrón, comparaciones completas y diferencias dentro de la suma de exactitudes; «no aceptable» bloquea | PR-16, validación de la medición | Confiar solo en el resultado declarado |
| `contrasena_panel: no` bloquea en FR-15; `portal_no_lo_permite`, no | PR-15, paso 6: la clave de fábrica se cambia en la visita, salvo que el portal no lo permita | Que ninguna opción bloquee |
| La polaridad es un solo campo, aunque FR-17 la nombra dos veces (4 y 4b) | Es la misma verificación | Dos campos que se pueden contradecir |
| El vencimiento de la garantía es opcional | Sin comprobante no hay fecha que anotar | Exigirlo |
| El reemplazo copia los datos del original | Corregir un dato no obliga a recargar unos cincuenta campos | Borrador vacío |
| `GET /plantillas/{tipo}` publica los campos | `datos` es un objeto libre en OpenAPI: sin esto no hay forma de conocerlos | Un DTO por plantilla y versión |
| Sin clave foránea a `devices` | Igual que las demás tablas del SGC: el registro sobrevive al equipo | `RESTRICT`: impediría borrar equipos |
| Los textos que parecen contener una clave se rechazan | «No anotar claves» (FR-15 y FR-17) | Solo advertirlo; el filtro ayuda, pero no detecta todo |

## Límites conocidos

- La inmutabilidad la garantiza la aplicación. Un cambio directo en MySQL no se impide: lo delata la huella.
- FR-15 y FR-17 siguen en borrador en `datamaq-sgc`. Cuando cambien, se agrega la versión nueva a las plantillas.
