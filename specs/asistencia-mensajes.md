# Spec: conversaciones de asistencia

> **Estado:** en construcción (en `develop`, falta la prueba en staging y publicar) · **Fecha:** 2026-12-23 · **Issue:** `datamaq-automation/0-datamaq-orquestador#325`
> **Decisión:** `decisions/2026-12-23_asistencia-responde-desde-chatwoot.md` (repo padre)

## 1. Objetivo y Contexto
DataMaq contesta los casos desde Chatwoot y el cliente lee y responde en la app. La app habla solo con este backend, que guarda los
mensajes y es la fuente del caso y de su estado. Si falta `ASISTENCIA_CHATWOOT_URL`,
`ASISTENCIA_CHATWOOT_INBOX` o `ASISTENCIA_CHATWOOT_WEBHOOK_SECRET`, nadie puede escribir y todo lo demás sigue igual.

### Contrato HTTP (`/api/v1/asistencia`)

| Ruta | Respuesta |
|---|---|
| `POST /casos/{id}/mensajes` `{texto, clave_envio}` | 201 `Caso`; 200 si se repite la clave con el mismo texto |
| `POST /casos/{id}/leido` `{hasta_mensaje_id}` | 204. Nunca retrocede. Para `superadmin` no guarda nada |
| `GET /sin-leer` | `{casos}`. Para `superadmin`, 0 |

- `Caso` suma `mensajes` (del más viejo al más nuevo) y `puede_escribir`. `CasoResumen` suma `respuestas_sin_leer`.
- `Caso` suma `origen`: `formulario` o `asistente`. Con `asistente`, la descripción ya está entre los mensajes.
- `Mensaje`: `{id, autor, texto, creado_en, entrega, opciones}`. `autor`: `yo`, `otra_persona`, `asistente` (el robot), `datamaq` (una persona).
  `entrega`: `pendiente`, `entregado`. `id` es opaco: vale el orden de la lista. `opciones: {titulo, valor}[]`: valen solo las del último.
- Errores: 403 `forbidden` (`superadmin` o sesión no personal), 404 `caso_no_encontrado`, 409 `clave_envio_reutilizada`, 409
  `canal_apagado`, 422, y 429 `{"detail": "limite_de_mensajes", "segundos": N}` con `Retry-After`: 20 por usuario en 10 minutos.
- Escribir en un caso resuelto lo reabre y marca como leído lo anterior. Las respuestas de hace más de 30 días no cuentan como sin leer.

### Panel con asistente automático

| Ruta | Respuesta |
|---|---|
| `GET /inicio` | `{disponible, texto, opciones, conversacion}`. No guarda nada |
| `POST /conversaciones` `{texto o valor, clave_envio, contexto?}` | 201 `Conversacion`; 200 si se repite la clave |
| `POST /conversaciones/{id}/mensajes` `{texto o valor, clave_envio}` | 201 `Conversacion`; 200 si se repite o la opción llegó tarde |
| `GET /conversaciones/{id}` | `Conversacion` |
| `POST /conversaciones/{id}/leido` `{hasta_mensaje_id}` | 204 |

- `Conversacion`: `{id, atiende, mensajes, puede_escribir, caso_id}`. `atiende`: `asistente` o `persona`.
- El asistente no aparece si falta `ASISTENCIA_CHATWOOT_CUENTA` o `ASISTENCIA_CHATWOOT_BOT_TOKEN`, ni para `superadmin`.
- **El caso nace con el pase a una persona**, y recién ahí sale el correo interno. Antes, la conversación la ve solo su autor.
- **Una sola sin terminar por usuario.** Tras 24 h sin mensajes ya no se retoma. Termina sin caso con «Con esto me alcanza».
- **Guion:** motivo, planta, equipo, diagnóstico y pase. El motivo va primero porque las opciones de `/inicio` salen antes de conocer el
  `contexto`, que resuelve la planta y sugiere el equipo. Un contexto sin permiso se ignora.
- «Hablar con una persona» va siempre. No hay más de 8 opciones: con más equipos o plantas, se busca por nombre.
- Si no entiende dos veces seguidas, pasa a una persona. La planta no se puede saltear: define quién ve el caso.
- Un `valor` que no es de la última pregunta la repite, sin guardar un mensaje del cliente.
- Errores propios: 404 `conversacion_no_encontrada` y 409 `conversacion_cerrada`.
- Los textos están en `src/domain/asistencia/textos_guion.py`. Los aprueba el dueño antes de producción.

### Aviso a la app por `/ws/live`

```json
{"topic": "asistencia/conversacion", "data": {"conversacion_id": "…", "caso_id": "… o null"}, "received_at": "…"}
```

- Dice que algo cambió, sin el texto. La app vuelve a pedir el caso o la conversación, y `GET /sin-leer`. Puede llegar repetido, y se
  pierde si el socket estaba cortado: al reconectar hay que pedir todo de nuevo.
- Con caso lo recibe quien ve la planta, y `superadmin`. Sin caso, solo su autor.
- Depende de que haya un solo proceso (`docs/adr-001-no-redis-cache.md`).

### Chatwoot (v4.21.0)

- **Entrada:** `POST /webhooks/chatwoot`, autenticado por la firma: HMAC-SHA256 de `"{timestamp}.{cuerpo}"` con el secreto de la bandeja.
  401 si no coincide o tiene más de 5 minutos, 413 con más de 1 MB (antes de calcular la firma) y 404 con el canal apagado.
- El webhook no trae el mensaje a la base: solo pide releer esa conversación por la API pública. Se ignora con 200 todo lo que no sea un
  mensaje público de una persona o un cambio de estado que este servidor no hizo.
- **Sin consultas por reloj.** Se relee al llegar un webhook, al abrir la conversación (como mucho cada 30 s) y una vez al arrancar, para
  las no resueltas. Cada 30 s se mira solo la base local, por envíos para reintentar y conversaciones abandonadas.
- **Chatwoot no reintenta un webhook de bandeja.** Si se pierde uno, el mensaje aparece en la próxima relectura.
- **Salida:** primero se lee y después se escribe, así un envío sin confirmar no se repite. Los fallos se espacian de 1 minuto a 1 hora.
- **Una persona interviene antes del pase:** el asistente calla y nace el caso, si ya se sabe la planta.
- El token del asistente alcanza a toda la cuenta. El número de conversación sale solo de la respuesta de Chatwoot al abrirla, y antes
  de escribir se comprueba que sea de ese contacto.

### Correo al cliente

- A quien abrió el caso, si pasaron 2 minutos y no leyó la respuesta. Lleva la planta y el enlace, nunca el contenido.
- **Uno por tanda:** no sale otro en esa conversación hasta que la lea. Las respuestas de hace más de 24 h no se avisan.
- No sale si el usuario está inactivo o perdió la planta, ni antes de que haya caso.
- `ASISTENCIA_CORREO_CLIENTE`: `apagado` (por defecto), `internos` (solo a `ASISTENCIA_EMAIL_DESTINATARIOS`) o `clientes`, que vale
  solo si `FRONTEND_URL` es la app de producción: staging tiene usuarios copiados de producción.
- Con el servidor de correo caído se reintenta en la vuelta siguiente. Si rechaza un mensaje, ese no se repite.

## 2. Dominio & Puertos
- `asistencia_conversaciones`: una por caso. Sin `caso_id`, el cliente habla con el robot y el caso todavía no existe. Guarda el enlace
  con Chatwoot y la próxima vez que hay que atenderla.
- `asistencia_mensajes`: únicos `(usuario_id, clave_envio)` y `(conversacion_id, chatwoot_mensaje_id)`.
- `asistencia_lecturas`: hasta qué mensaje leyó cada usuario.
- **Conservación:** `asistencia_casos.resuelto_en` guarda cuándo se resolvió y se vacía al reabrir. Una conversación sin caso cuenta desde
  `cerrada_en`. Mensajes y lecturas se borran por `conversacion_id`. El plazo no está definido y no hay purga.

## 3. Casos de Uso & DTOs
- `EnviarMensajeUseCase`, `ConsultarMensajesUseCase` y `ConversarUseCase`, con las reglas del guion en `GuionAsistencia`. `SincronizarConversacionesUseCase`
  lleva y trae los mensajes de Chatwoot, y `AvisarRespuestasUseCase` manda el correo al cliente, en el mismo bucle.
- El texto no va a logs ni a la auditoría.
- **Staging:** el refresco reemplaza los textos y borra el enlace con Chatwoot de producción.

## 4. Matriz de Pruebas
En `tests/unit/`: `test_asistencia_mensajes_api.py`, `test_asistencia_conversaciones_api.py`, `test_asistencia_guion.py`,
`test_asistencia_sincronizacion.py`, `test_asistencia_tiempo_real.py`, `test_asistencia_correo_cliente.py` y `test_refrescar_staging_asistencia_mensajes.py`.
