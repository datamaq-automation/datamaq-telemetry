# Alertas: cuándo se abren, se agrupan y se avisan

## Confirmación y duplicados

- Una medición fuera de rango no alcanza: `FiltroPersistenciaTemporalService` (`persistencia_alertas.py`) exige lecturas
  consecutivas. Una lectura normal reinicia la cuenta.
- Si ya hay una alerta abierta del mismo medidor, tipo y fase, no se abre otra: suma `ocurrencias` y actualiza
  `ultima_deteccion_en`, los valores y la severidad. `disparada_en` no cambia. La repetición se publica en vivo, pero no
  se vuelve a avisar.
- Las alertas que manda el propio medidor (subtópico `event`) no se agrupan.
- `scripts/consolidar_alertas_duplicadas.py` une duplicadas viejas. Simula salvo `--aplicar`.

## Equipo sin comunicación

| Momento | Qué pasa | Variable |
|---|---|---|
| 15 minutos sin datos | Se marca `OFFLINE` | `DISPOSITIVO_OFFLINE_TIMEOUT_S` (900) |
| 2 horas sin datos | Se abre la alerta y sale el correo | `DISPOSITIVO_OFFLINE_ALERTA_TIMEOUT_S` (7200) |

La alerta y el correo salen solo con `DISPOSITIVO_OFFLINE_ALERTA_HABILITADA` encendida (apagada por defecto). Lo
controla `vigilancia_conectividad.py`, cada 60 s.

- **Un correo por gateway:** los medidores internos de un Pro15 comparten equipo físico y correo. Si calla uno solo, se
  avisa ese.
- **Un correo de vuelta:** se espera a los demás equipos del gateway hasta 15 minutos.
- La alerta la abre y la cierra solo el monitor, por hora de recepción. Un dato reenviado puede tener una hora vieja.
- Un mensaje retenido por el broker se descarta: se repite en cada reinicio y daría una vuelta falsa.
- Cerrar la alerta a mano no avisa que el equipo volvió. Si sigue sin transmitir, se abre otra.

### Reintento del correo

`device_alerts.aviso_correo` guarda qué correo falta: `corte_pendiente` → `corte_enviado` → `vuelta_pendiente` →
`completo`. Si el equipo volvió antes de avisar el corte, queda `corte_y_vuelta_pendiente` y sale un solo correo. `NULL`
significa que no hay nada que mandar. Si no hay conexión con el servidor de correo, se reintenta en la vuelta siguiente.
Puede salir repetido si el servicio se cae entre el envío y el guardado: se prefiere eso a perderlo.

## Potencia negativa y transformador invertido

Ver [`deteccion-anomalias-fases-y-polaridad.md`](deteccion-anomalias-fases-y-polaridad.md).

## Potencia negativa y TI invertido

- `POTENCIA_NEGATIVA` mira el total (menos de -100 W) y `TI_INVERTIDO`, cada fase (-500 W y 5 A). En los dos casos la
  potencia tiene que superar además el 3 % de la aparente. Fundamento y parámetros:
  [`deteccion-anomalias-fases-y-polaridad.md`](deteccion-anomalias-fases-y-polaridad.md).
- Si una alarma de TI dura 30 minutos, sale un correo interno por equipo a `ALERTAS_TI_DESTINATARIOS` (vacía por
  defecto: no sale nada).
