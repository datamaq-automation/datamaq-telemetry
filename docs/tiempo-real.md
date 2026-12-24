# Telemetría en vivo: `/ws/live` y modo ráfaga

Cómo llega un dato del medidor a la pantalla y qué controla cada paso.

## Conexión

`WS /ws/live` (`src/infrastructure/fastapi/ws_live.py`). El token viaja en la cookie `datamaq_token` o en
`Authorization: Bearer`. El socket se acepta antes de validar, para que el navegador pueda leer el código de cierre.

| Código | Motivo | Qué hace la app |
|---|---|---|
| `4401` | Token inválido, sesión revocada, cuenta dada de baja o integración desconectada | Ir al inicio de sesión |
| `1008` | El `Origin` no está permitido (`CORS_ORIGINS` más los orígenes de Cybersyn). CORS no protege los WebSocket: se controla acá | No reintentar |
| `1013` | La base no respondió al revalidar | Reconectar |

- En cada latido (25 s) se revalida la sesión y se actualizan las plantas y el acceso a costos. El rol y la organización
  salen del token hasta el próximo inicio de sesión, igual que en HTTP.
- `ping` responde `pong`.

## Quién recibe qué

Un evento llega solo a quien puede ver la planta del medidor. `superadmin` ve todo. Si no se puede resolver la
organización del medidor, lo ve solo `superadmin`.

## Mensajes

`{"topic": "m/wifi/<UID>/inst", "data": {…}, "received_at": "…Z"}`. En `inst`, `data` es el mismo
`LecturaInstantaneaDTO` que devuelve REST, incluida `analitica`. En los demás subtópicos es el contenido que mandó el
medidor. `harmonics` no se retransmite.

## Suscripción y ráfaga

En ráfaga (`realtime_sync_mode`, 120 s) el medidor publica cada pocos segundos, y eso gasta su cuota de datos. Por eso
se pide solo para los medidores que alguien mira:

- La app manda `{"action": "subscribe", "device_uid": "…"}` o `"device_uids": […]`, y `unsubscribe` al salir. **Sin
  suscripción no hay ráfaga**, aunque el cliente esté conectado.
- Se renueva cada 60 s y al suscribirse, si nadie miraba ese medidor.
- Tope: 2 renovaciones por minuto y por medidor (`limitador_rafaga.py`).
- Se omiten los medidores que no publicaron en los últimos 10 minutos (`alcance_tiempo_real.py`).
- El backend recibe el eco de su propio comando (`…/conf/com`) y lo descarta sin procesarlo.

Eventos para buscar en el log: `realtime_mode_auto_renovado`, `realtime_renovacion_limitada`, `ws_auth_rechazada`,
`ws_origin_rechazado`.

## Un solo proceso

El backend corre con `--workers 1`. El listener MQTT y sus cachés viven en memoria: con más procesos, cada mensaje se
ingeriría varias veces.

## Entornos que no deben escribir

| Variable | Apagada o encendida, qué hace |
|---|---|
| `INGESTA_PERSISTENCIA_HABILITADA=false` | La ingesta publica en vivo, pero no guarda (`ingesta_sin_escritura.py`) |
| `MQTT_COMANDOS_HABILITADOS=false` | No manda comandos a los medidores, tampoco la ráfaga |
| `API_SOLO_LECTURA=true` | Rechaza las escrituras HTTP, salvo `API_SOLO_LECTURA_EXCEPCIONES` |
| `MQTT_HABILITADO=false` | No arranca el listener: tampoco hay datos en vivo |
