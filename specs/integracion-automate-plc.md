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

**Estado:** contrastado con 10 mensajes reales anonimizados (`tests/fixtures/automate/muestras_fw141.jsonl`):
3 `data/up`, 2 `inst/block`, 1 `inst/io`, 2 `onoff`, 2 `status`. Red, correo, nombres y MAC son ficticios y las
fechas se corrieron al 2026-01-01 conservando hora y `-03:00`. **Ninguna muestra tiene P1 accionado**, así que
la producción desde el acumulado solo está probada con datos sintéticos.

### 5.0 Qué muestran las muestras

- `data/up`: lista de `{id, t, v}`; `t` con `-03:00`, sin fracción; `v` número con decimal. Solo ids 101 y 105.
- Tres `t` distintas (18:30, 19:20, 19:35) con el mismo valor (101 = 154083, 105 = 10400): no son reenvíos, se
  guardan las tres y suman 0.
- `t` va detrás de la recepción: unos 5 min en dos muestras y unos 44 min en la primera, que llegó junto con
  `onoff` y `status` al empezar. La causa no está confirmada (retenido, bufferizado o publicación diferida). El
  `status` vivo coincide con el reloj del servidor (`power_on` + `uptime`), así que no parece desvío de reloj.
  Por eso `data/up` no dispara el aviso de desvío.
- El primer `status` (`power_on` + `uptime` = 18:47:53) se recibió 26 min después de generado: sugiere que
  `status` queda retenido o encolado. Un retenido marcaría en línea a un equipo apagado (comportamiento previo a
  este cambio, no verificado).
- Tras un reinicio por software (`ESP_RST_SW`) el total y el diario conservan su valor.
- `inst/io`: `{used, free}` con items `{t: puerto, m: modo, v}`; A1 y A2 traen además `r`.
- `inst/block`: `{i, b: [[n, n, n]...]}`. SUPUESTO sin confirmar: primera columna bloque, segunda tipo, tercera
  valor. Algunas filas repiten 154083 y 10400 y otras valen 0 recién arrancado. No se interpreta.
- `onoff`: `device_info`, `power_on`, `power_off`, `reset_reason`. Cuenta como presencia; de sus valores no se
  registra nada. No hay muestra del aviso de desconexión (LWT).

### 5.1 Qué hace la ingesta con cada tópico

| Tópico | Tratamiento |
|---|---|
| `data/up/v1` | Lista de `{id, t, v}`; `id` es la variable del diagrama. Se guarda cada valor en `lecturas_variable_automate` |
| `inst/io/v1`, `rt/io/v1` con `{used, free}` | Presencia; sin fecha no se ingiere, aviso `automate_formato_sin_soporte` |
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
  `reinicios`. Baja menor: `retrocesos`, no suma ni baja la referencia: vuelve a sumar recién al superar el máximo
  anterior (#603). Si el equipo sigue contando desde el valor atrasado, ese tramo queda sin contar.
- Clave única `(dispositivo, variable, t, valor)`: dos valores distintos en el mismo segundo se guardan los
  dos y se ordenan de forma determinista (primero los que continúan la cuenta, de menor a mayor).
- `produccion_automate` (conteo por flancos de `inst/io`) no se toca y **no se suma** a la producción por
  acumulados. Los eventos que llegan por `data/up` nunca alimentan ese conteo.
- El reporte ISO 50001 y el CUSUM usan este mismo cálculo (0-datamaq-orquestador#324). Informan un hueco, sin
  valor, si falta una lectura en los 7 días previos o en las últimas 24 horas del período, o si hubo un retroceso.
  Un reinicio desde cero se cuenta como en el resumen y se avisa que falta el tramo entre la última lectura y él.
- Un período que solo tiene el conteo anterior por flancos queda como hueco: usarlo daría un número distinto al
  del resumen. Quien tenga el dato real puede pasarlo en `unidades_producidas`.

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

| Supuesto | Evidencia |
|---|---|
| `data/up` es una lista de `{id` entero, `t` ISO 8601 con offset, `v}` | Confirmado |
| 101 es el total y 105 el diario, para todos los equipos (configuración global) | Los ids existen; su significado no está probado |
| El total crece al producir | Sin evidencia (P1 nunca accionado) |
| El total se conserva ante reinicios | Confirmado para reinicio por software; tras corte de energía no hay valor anterior para comparar |
| Un reinicio del contador vuelve a cero; la mitad separa reinicio de retroceso | Sin evidencia |
| El diario se reinicia cerca de las 23:58 | Sin evidencia |
| Lo contado sin conexión llega después | Sin evidencia |
| `t` es la hora del hecho (la producción se atribuye a ella) | Sin evidencia; llega con atraso |
| El orden dentro de un mensaje es el de los hechos | Sin evidencia (una sola `t` por variable) |
| Se publica cada 30 s (`p:30000`) | No observado: las `t` distan 50 y 15 min (no consta que sean mensajes consecutivos) |
| Eventos digitales llegan por `data/up` con el id de variable | Sin muestra |

Un mensaje idéntico repetido dentro de `MQTT_DEDUP_VENTANA_SEGUNDOS` lo descarta el listener.

### 5.6 Muestras que faltan (anonimizadas)

Conservar `t`, `id`, `v`, nombres de claves, orden de llegada, hora de recepción y la marca de mensaje retenido.

| Qué | Cantidad | Para confirmar |
|---|---|---|
| `data/up` con la máquina produciendo y P1 accionado, con el conteo real anotado | todos, 1 hora | que 101 y 105 cuentan bolsas, período de publicación, sentido de `t` |
| `data/up` entre 23:55 y 00:05 ART | todos, de una o más noches | reinicio diario del 105 y que el 101 no se reinicie |
| Corte de red y reconexión, produciendo | desde 5 min antes hasta 30 min después | sección 5.4, reenvíos, orden, causa del atraso |
| Corte de energía, con la última lectura previa | ídem | si el total es retentivo y a qué valor vuelve |
| Los mismos tópicos con la marca `retain` | los que haya | si `status`, `onoff` y `data/up` quedan retenidos |
| Aviso de desconexión (LWT) | 1 | forma del `onoff` de corte |
| Evento digital por `data/up`, y el diagrama | 10 flancos, lentos y rápidos | ids de las variables digitales, columnas de `inst/block` |
| `datalogger/v1` en hexadecimal, con lo accionado y su hora | 2 | formato binario (revisar datos sensibles) |
| `rt/io`, `ka` | 2 de cada uno | forma real |

### 5.7 Pendiente

- Mostrar la producción en la app (app-datamaq#120). La API está en la sección 6; la serie diaria queda fuera.
- Verificar el conteo contra la máquina (datamaq#247).
- La disponibilidad por pulsos (marcha/parada del canal 1) sigue dependiendo de `inst/io` en `{id, t, v}`; con
  los formatos de fw V1.4.1 no se alimenta.
- Despliegue: confirmar que el `MQTT_TOPIC_PREFIX` del servidor incluya `auto24v4m/#` (no se verificó).

---

## 6. Resumen de producción por máquina (#547)

### 6.1 Vínculo máquina y Automate

`machines.device_id` es el medidor (marcha y parada). `machines.automate_device_id` (nulable, único) es el
Automate que cuenta, y `machines.production_unit` (nulable) lo que cuenta en esa máquina. Los carga
`scripts/provision_confeccionadora.py` (`--automate-id`, `--unidad`), también sobre una máquina anterior; no
reemplaza un Automate ya vinculado. No hay endpoint para editarlos.

Opciones descartadas: tabla `machine_devices` con rol (general de más para un solo rol nuevo); reutilizar
`loads.automate_device_id` (es el vínculo de cargas NILM, no de máquinas, y exigiría crear una carga ficticia);
deducirlo por la planta (ambiguo con dos Automates o dos líneas); declararlo en `data` (la máquina vive en MySQL).

El Automate solo se muestra si está en la misma planta que el medidor: si se reasigna, la respuesta es
`SIN_EQUIPO`. La autorización es la de la máquina (404 para otra organización o planta no asignada).

### 6.2 `GET /api/v1/produccion/maquinas/{maquina_id}/resumen`

| Campo | Significado |
|---|---|
| `estado` | `SIN_EQUIPO` (sin Automate en la planta), `SIN_DATOS` (nunca llegó el contador total), `OK` |
| `unidad` | La declarada en la máquina; null si no hay |
| `zona_horaria` | `zona_horaria` de la planta en el YAML; sin declarar, `America/Argentina/Buenos_Aires` |
| `total.unidades`, `total.leido_en` | Último valor del contador total y su `t`. No es el histórico de la línea |
| `hoy.desde`, `hoy.hasta` | Medianoche local de la planta y el momento de la consulta; ventana `[desde, hasta)` |
| `hoy.unidades` | Suma de incrementos. null si ninguna lectura de hoy tiene otra anterior; 0 si la tiene y no creció |
| `hoy.base_en` | `t` de la última lectura anterior a `desde` o, si no hay, de la primera de hoy |
| `hoy.lecturas` | Lecturas en la ventana. La base cuenta solo si cae adentro |
| `hoy.reinicios`, `hoy.retrocesos` | Como en 5.2 |
| `ultima_lectura_en`, `hora_confiable` | De la última lectura del contador total (no de otras variables ni del `status`) |

Con `estado` `OK`, `hoy.unidades` puede ser null (sin lecturas hoy). Un `base_en` muy anterior a `desde` significa
que `hoy` puede incluir producción previa a la medianoche. Las fechas van en UTC con zona. `total` toma la `t`
más alta recibida; una `t` posterior a la consulta no entra en `hoy`.

### 6.3 Supuestos

- Que el contador 101 corresponda al sensor de P1 no está verificado.
- El dueño confirmó que el sensor de P1 de la línea de Delta da un pulso por bolsa: esa máquina puede
  declararse en `bolsas`. No vale para otras. No está verificado contra conteo físico (datamaq#247).
