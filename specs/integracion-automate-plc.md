# Especificación Técnica: Integración del Powermeter Automate 24V-4M

## 1. Alcance y Contexto

Esta especificación define el diseño de ingesta, protocolo y enrutamiento para el autómata **Powermeter Automate 24V-4M** en la plataforma **Datamaq Telemetry**.

El Automate 24V-4M es un PLC industrial dual-core (ESP32) equipado con:
- 12 puertos digitales configurables E/S (P1 a P12).
- 12 entradas analógicas (0-10V / 4-20mA).
- 2 salidas analógicas (A1 y A2).
- Interfaces de comunicación: Ethernet (RJ45), Wi-Fi, RS485 (Modbus RTU), Modbus TCP.

---

## 2. Ingesta MQTT y Enrutamiento Multi-Tópico

### 2.1 Ampliación de Suscripciones en el Listener

Actualmente el backend escucha bajo el prefijo `MQTT_TOPIC_PREFIX = "m/wifi/#"`. Se extenderá para admitir suscripciones múltiples:
- `m/wifi/#` (Medidores de energía)
- `auto24v4m/#` (Autómatas 24V-4M)

### 2.2 Despacho por Namespace de Tópico

```
Tópico MQTT Entrada
  ├── m/wifi/<MAC>/<subtopic>     ──► IngestarTelemetriaUseCase (Mediciones Eléctricas)
  └── auto24v4m/<ID>/<subtopic>   ──► IngestarAutomateUseCase (Señales de E/S y Estado PLC)
```

---

## 3. Topología de Tópicos del Automate 24V-4M

| Tópico | Subtópico | Función |
|---|---|---|
| `auto24v4m/{id}/status/v1` | Status | Telemetría de conectividad (IP, RSSI, uptime, memoria) |
| `auto24v4m/{id}/inst/io/v1` | Telemetría I/O | Estado instantáneo de puertos digitales P1..P12 y analógicos A1..A2 |
| `auto24v4m/{id}/inst/block/v1` | Bloques Lógicos | Estado de bloques de función interna del PLC |
| `auto24v4m/{id}/onoff/v1` | Conexión / LWT | Notificación de encendido/desconexión |
| `auto24v4m/{id}/conf/com` | Comandos | Recepción de comandos remotos (salidas, setpoints) |
| `auto24v4m/{id}/conf/rta` | Respuestas | Confirmación de comandos aplicados |

---

## 4. Fusión de Estados de Disponibilidad (Smart Plus + Automate)

Cuando una `Maquina` tiene asociados tanto un medidor Smart Plus como un Automate:

1. **Estado de Marcha/Parada (Smart Plus):**
   - Calculado por la regla de potencia activa $P(t) > \text{on\_threshold\_w}$.
2. **Causal del Evento (Automate 24V-4M):**
   - Cuando la potencia cae por debajo del umbral de marcha y se activa una entrada digital del Automate (ej: P1=Paro Emergencia, P2=Falla Térmica, P3=Falta de Material):
   - El `EventoDisponibilidad` se registra con:
     - `estado`: `PARADA`
     - `tipo_parada`: `NO_PROGRAMADA`
     - `origen`: `AUTOMATA`
     - `comentario` / `notes`: Código o descripción de la señal física recibida desde el PLC.

---

## 5. Formatos de fw V1.4.1 y producción por acumulados (#540, #546)

**Estado:** implementado con datos sintéticos. **No está probado con datos de la captura**: las muestras no
están en el repo (contienen datos de red y un correo). Todo lo marcado como SUPUESTO sale de la descripción de
los Issues o es una decisión de diseño sin contrastar.

### 5.1 Qué hace la ingesta con cada tópico

| Tópico | Tratamiento |
|---|---|
| `data/up/v1` | Lista de `{id, t, v}`; `id` es la variable del diagrama. Se guarda cada valor en `lecturas_variable_automate` |
| `inst/io/v1`, `rt/io/v1` con `{used, free}` | Cuentan como presencia; aviso `automate_formato_sin_soporte` |
| `inst/io/v1`, `rt/io/v1`, `datalogger/v1` en `{id, t, v}` | Como antes (puertos 1 a 12, flancos) |
| `inst/block/v1` y cualquier otro subtópico | Presencia y aviso `automate_formato_sin_soporte` |
| `datalogger/v1` binario | No se decodifica ni se guarda; aviso `automate_datalogger_binario_sin_soporte` con el tamaño |
| `status/v1`, `onoff/v1`, `ka` | Solo conectividad |

Los avisos salen a lo sumo una vez cada 10 minutos por causa, informan cuántos se omitieron y no incluyen
valores del payload.

`v` acepta número, booleano o texto numérico con punto decimal. Lo demás se avisa y se descarta, igual que una
`t` ilegible o un acumulado negativo.

### 5.2 Producción

- Fuente única: el acumulado total (`AUTOMATE_VARIABLE_TOTAL`, 101). El diario (`AUTOMATE_VARIABLE_DIARIO`,
  105) se guarda y no se usa: su ventana de reinicio no está confirmada.
- Se calcula al consultar (`CalcularProduccionAutomateUseCase`) como suma de incrementos ordenados por `t`. No
  hay estado en memoria: reenvíos, desorden y reinicios del proceso no cambian el resultado.
- Ventana `[desde, hasta)`. Cada incremento se asigna a la lectura posterior; las ventanas contiguas suman
  exacto.
- Baja a menos de la mitad del valor anterior: reinicio desde cero, se suma el valor nuevo y se cuenta en
  `reinicios`. Baja menor: `retrocesos`, no suma.
- Clave única `(dispositivo, variable, t, valor)`: dos valores distintos en el mismo segundo se guardan los
  dos y se ordenan de forma determinista (primero los que continúan la cuenta, de menor a mayor).
- `produccion_automate` (conteo por flancos de `inst/io`) no se toca y **no se suma** a la producción por
  acumulados. Los eventos que llegan por `data/up` nunca alimentan ese conteo.

Alternativas descartadas: reutilizar `produccion_automate` (su clave es `(dispositivo, canal, t)` y su
`acumulado` es el conteo propio del servidor; mezclarlos contaría dos veces); derivar al ingerir (el desorden
obligaría a recalcular filas guardadas); usar el diario como fuente; clave sin `valor` (perdería una de dos
lecturas del mismo segundo).

### 5.3 Eventos digitales

`AUTOMATE_VARIABLES_DIGITALES=variable:canal,...` (vacío por defecto) manda esas variables al registro de
estados de contactores. Mientras esté vacío, los valores quedan crudos y se avisa `automate_variable_desconocida`.
Los guardados antes de configurar el mapeo no se convierten solos en estados.

Flancos del mismo segundo (solo marcas sin fracción; con milisegundos la misma `t` sigue siendo la misma
lectura): dentro de un mensaje cada cambio se corre 1 ms; en mensajes separados se admite un
segundo cambio y los siguientes de ese segundo se tratan como atrasados (no se distinguen de un reenvío).

### 5.4 Sin conexión

**Sin confirmar** qué hace el equipo con lo contado sin conexión. Con el diseño actual:

- si el total sigue contando sin red, no se pierde nada: aparece junto, en la hora de la primera lectura
  posterior al corte (no se reparte dentro del corte);
- si además reenvía lo bufferizado por `data/up` con su `t` original, se ubica solo en su hora;
- si lo reenvía solo por `datalogger` binario, hoy no se lee;
- si el contador se reinicia durante el corte, se pierde lo contado entre la última lectura y el reinicio.

### 5.5 Supuestos

1. `data/up` es una lista JSON de objetos con `id` entero, `t` ISO 8601 con offset y `v`.
2. 101 es el total y 105 el diario, para este diagrama y para todos los equipos (la configuración es global).
3. El total es monótono, retentivo ante cortes de energía y no desborda en un rango conocido.
4. Un reinicio vuelve a cero; el umbral de la mitad separa reinicio de retroceso.
5. El reloj del equipo es correcto: una `t` errónea ubica la lectura en otra ventana.
6. El orden dentro de un mensaje es el orden de los hechos.
7. `p:30000` es un período de 30 s (no afecta el cálculo, sí la resolución temporal).
8. Un mensaje idéntico repetido dentro de `MQTT_DEDUP_VENTANA_SEGUNDOS` lo descarta el listener.

### 5.6 Muestras a pedir a DevOps (anonimizadas)

Anonimizar MAC (en tópico y payload), IP, SSID, correo, contacto y ubicación. Conservar `t`, `id`, `v`, nombres
de claves, orden de llegada y la hora de recepción de la captura.

| Qué | Cantidad | Para confirmar |
|---|---|---|
| `data/up/v1` en producción continua | 50 mensajes consecutivos | supuestos 1, 3, 7; qué otras variables vienen |
| `data/up` entre 23:55 y 00:05 ART | todos, de una o más noches | ventana de reinicio del 105 y que el 101 no se reinicie |
| Corte de red y reconexión | desde 5 min antes hasta 15 min después | sección 5.4, reenvíos y orden |
| Corte de energía o reinicio del equipo | ídem, con `onoff` y `status` | si el total es retentivo y a qué valor vuelve |
| Reenvíos (mismo `id` y `t` repetidos) | todos los que haya | idempotencia real |
| Dos mensajes con la misma `t` | 5 casos | resolución y orden |
| Evento digital por `data/up`, y el diagrama | 10 flancos, con lentos y rápidos | ids de las variables digitales, tipo de `v` |
| `inst/io`, `inst/block` | 3 de cada uno | estructura de `used`/`free` y bloques |
| `datalogger/v1` | 2 mensajes en hexadecimal, con lo accionado y su hora | formato binario (revisar que no traiga datos sensibles) |
| `rt/io`, `ka`, `status` | 2 de cada uno | forma real |

El conteo real de bolsas en una ventana anotada permite contrastar el resultado.

### 5.7 Pendiente

- Exponer la producción en la API y la app (#547): endpoint que use `CalcularProduccionAutomateUseCase` y
  restrinja por la organización dueña.
- La disponibilidad por pulsos (marcha/parada del canal 1) sigue dependiendo de `inst/io` en `{id, t, v}`; con
  los formatos de fw V1.4.1 no se alimenta.
- Despliegue: confirmar que el `MQTT_TOPIC_PREFIX` del servidor incluya `auto24v4m/#` (no se verificó).
