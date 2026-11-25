# Runbook: puesta en marcha del Automate 24V-4M en Madygraf

Confeccionadora de bolsas. Contador de producción en P1. Issue `datamaq-automation/datamaq-telemetry#291`.
Guía técnica: [`docs/guia-configuracion-automate-planta.md`](guia-configuracion-automate-planta.md).

Este runbook no ejecuta nada: cada paso tiene un responsable. Ningún paso de escritura en producción se hace sin
confirmación del dueño.

---

## 1. Quién hace qué

| Rol | Qué hace | Qué NO hace |
|---|---|---|
| **Dueño (planta)** | Cablea P1 al contador de pulsos. Alimenta el equipo y lo conecta a la red de planta. Configura el broker, usuario, TLS y topic base en el equipo. Confirma la hora y la zona del equipo. Autoriza cada escritura en producción. | No toca el broker ni la base. |
| **DevOps (broker y VPS)** | Da de alta los usuarios del broker: `automate-madygraf` (escritura en `auto24v4m/#`, lectura de `auto24v4m/+/conf/#`) y `monitoreo-automate` (solo lectura de `auto24v4m/#`). Configura `AUTOMATE_TZ` en el entorno del servicio. Verifica Mosquitto. Ejecuta el alta en la VPS. | No da de alta el equipo en planta. |
| **Sesión de telemetría (verificación)** | Revisa el código y la configuración del backend. Corre la prueba sintética del alta. Verifica en la base, en solo lectura, que los datos entran con la hora y los conteos esperados. | No escribe en producción. No ve credenciales. No da de alta usuarios del broker. |

Las credenciales (contraseñas de los usuarios del broker) no se escriben en ningún documento ni en el repo. DevOps
las entrega al dueño por el canal acordado.

---

## 2. Prerrequisitos (antes de tocar planta)

1. **Zona horaria confirmada.** El dueño confirma en el equipo la zona configurada y si envía la hora con zona
   o sin zona. Si sin zona: DevOps configura `AUTOMATE_TZ=America/Argentina/Buenos_Aires` en el servicio (por
   defecto es `UTC`). Esto es una escritura en producción: requiere confirmación del dueño.
2. **Soporte TLS del firmware confirmado.** La documentación del repo no dice si el Automate soporta TLS en 8883
   (ver guía §3). Sin esa confirmación, no se configura el equipo.
3. **Usuarios del broker creados por DevOps** (`automate-madygraf`, `monitoreo-automate`), con confirmación del
   dueño. Las contraseñas las recibe el dueño, no quedan en el repo.
4. **Alta en la base (dry-run).** Con la sesión de telemetría se corre el script de alta con `--dry-run` y se revisa
   la salida. El alta real la hace DevOps con confirmación del dueño.

---

## 3. Pasos

### Paso A: alta en el backend (VPS, DevOps)

```bash
.venv/bin/python scripts/provision_confeccionadora.py \
  --smartplus-mac <MAC_SMARTPLUS> --automate-id <MAC_AUTOMATE> \
  --org "Cliente Confecciones" --planta "Planta Principal" --maquina "Confeccionadora de Bolsas"
```

Criterio: la salida dice que el Automate quedó registrado (o que ya existía), y la máquina existe.

### Paso B: configuración del equipo (planta, dueño)

En el Automate:
- Broker host: `mqtt.datamaq.com.ar`
- Puerto: **`8883`** (TLS). **No** 8884.
- Usuario: `automate-madygraf`. Contraseña: la que entregó DevOps.
- Client ID: la MAC del equipo, mayúsculas, sin separadores.
- Topic base: `auto24v4m/{id}/`.
- Hora: la zona confirmada en el prerrequisito 1.

Guardar y reiniciar el equipo. Anotar la hora del reinicio.

### Paso C: cableado de P1 (planta, dueño)

Contador de pulsos a P1, con el nivel que el equipo informa. Anotar la cantidad de pulsos que cuenta el contador
mecánico o visual durante una pasada conocida, para comparar después (ver §5).

---

## 4. Criterios de aceptación

Se cumplen todos, en este orden:

1. **Llega tráfico.** `monitoreo-automate` ve mensajes en `auto24v4m/#` (ver §5.1).
2. **Entra la hora correcta.** Las filas de `estados_entrada_automate` y `produccion_automate` tienen
   `t_utc` cercano a la hora real (desvío menor a `AUTOMATE_DESVIO_MAX_S`). Si `hora_confiable = false` y la zona
   configurada es la real, la hora es correcta.
3. **El conteo coincide.** Durante una pasada conocida, el número de filas nuevas en `produccion_automate` coincide con
   los pulsos contados en planta, dentro de la tolerancia que acuerde el dueño.
4. **No hay pérdidas de secuencia**, si el equipo envía `seq`. Si no lo envía, el criterio no aplica y se registra.

---

## 5. Verificación

### 5.1 Tráfico en vivo (solo lectura)

Con la cuenta `monitoreo-automate`:

```bash
mosquitto_sub -h mqtt.datamaq.com.ar -p 8883 --cafile <ISRG_ROOT_X1> \
  -u monitoreo-automate -P '<clave entregada por DevOps>' -t 'auto24v4m/#' -v -F '%t'
```

`-F '%t'` muestra solo el tópico. Para contar mensajes por tópico, contar líneas durante un intervalo.

### 5.2 Datos en la base (solo lectura)

Con una cuenta de solo lectura de la base de producción, `SELECT` sobre:

- `produccion_automate`: últimas filas por `device_id` y `canal`. El `acumulado` debe crecer de a uno por pulso.
- `estados_entrada_automate`: últimas filas. Revisar `hora_confiable` y `desvio_reloj`.
- `devices`: `estado` y `visto_por_ultima_vez` del Automate.

Las consultas se escriben en el canal acordado con DevOps. No se pega en el chat ni en un ticket filas de datos.

---

## 6. Estado fuera de línea (sin tráfico)

Cada mensaje del equipo, incluido `status`, actualiza `visto_por_ultima_vez`. Si no llega tráfico durante
`DISPOSITIVO_OFFLINE_TIMEOUT_S` (900 s por defecto), el monitor de salud:

- marca el dispositivo como `OFFLINE`,
- registra `dispositivo_marcado_offline` en el log,
- genera la alerta de corte de comunicación.

**Lista de revisión si el Automate deja de llegar** (en este orden, cada paso con su responsable):

1. Dueño: ¿el equipo tiene alimentación y cable de red? ¿Tiene la luz de conexión?
2. Dueño: ¿el equipo tiene la configuración de la §3, Paso B? ¿Se reinició después de un cambio?
3. DevOps: ¿el broker acepta la conexión? Revisar el log de Mosquitto (sin datos de credenciales) y que el usuario
   `automate-madygraf` no esté deshabilitado.
4. DevOps: ¿el servicio del backend está activo y suscripto a `auto24v4m/#`?
5. Dueño: ¿hay corte de internet en planta o de la red del equipo?

No cambiar la configuración del equipo ni el broker sin confirmación del dueño.

---

## 7. Rollback

Si el equipo debe dejar de enviar datos:

- Dueño: restaurar el broker anterior en el equipo, o desconectar el cable de red.
- DevOps: deshabilitar `automate-madygraf` en el broker.

Los datos ya guardados no se borran: el rollback no los modifica. Un borrado requiere decisión explícita del dueño.

---

## 8. Riesgos conocidos

- **Hora sin zona.** Si el equipo está en hora local y `AUTOMATE_TZ` queda en `UTC`, cada estado queda corrido tres
  horas. Las filas quedan con `hora_confiable = false`, así que se detecta, pero los datos ya guardados no se corrigen.
- **Contador de producción sin reinicio de cuenta.** El conteo de P1 es acumulado desde el alta. Un reinicio del
  backend no lo reinicia.
- **Cambio de asignación de canal.** Tarda hasta un minuto en verse en la ingesta (caché de la carga por canal).
- **TLS no confirmado** (ver §2, prerrequisito 2).
