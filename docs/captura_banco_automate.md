# Captura MQTT del Automate 24V-4M

Objetivo: ver **qué publica de verdad** el equipo (tópicos y formato) antes de adaptar la ingesta
(issue #540). El manual no define `inst/io`, que es lo que la ingesta espera hoy.

Hay dos formas: en la mesa (secciones 1 a 3) o, si el equipo ya está instalado y publicando en otro broker,
en remoto (sección 5).

En la mesa no toca producción: el broker es descartable y corre en la estación. El equipo, la estación y el cable
tienen que estar en la misma red local.

## 1. Arrancar la captura (estación)

```bash
cd /home/agustin/proyectos_software/datamaq/datamaq-telemetry
.venv/bin/python scripts/captura_banco_automate.py
hostname -I   # en otra terminal: la IP de la estación
```

Muestra el puerto (1884), el usuario `banco`, una clave descartable y el archivo de salida (en `reports/`,
ignorado por git). Necesita el paquete `mosquitto` instalado; no hace falta `sudo` para correrlo.

## 2. Configurar el Automate (portal web del equipo)

> **Antes de tocar la sección MQTT, sobre todo en un equipo ya instalado.** El portal advierte que una
> configuración errónea puede dejarlo incomunicado con la nube y que la **única** forma de revertirla es
> **restablecer de fábrica** (manual, figura de la sección 8.8). El usuario y la clave MQTT no se muestran, así
> que no se pueden anotar para volver. El restablecimiento borra la configuración del usuario: tener respaldado
> el diagrama y confirmado cómo se recupera la conexión con Powermate.

Anotar antes la versión de firmware y la dirección, el puerto, el nivel de seguridad y los tópicos MQTT.

| Sección | Valor |
|---|---|
| Ethernet | Conectado por cable, DHCP |
| Fecha y hora | Actualización automática por internet (NTP), zona UTC+00:00 |
| MQTT: broker y puerto | IP de la estación, 1884 |
| MQTT: usuario y clave | `banco` y la clave que muestra el script |
| MQTT: seguridad | Sin TLS (solo para la mesa) |
| MQTT: tópicos | Habilitados y con los nombres de fábrica |

En el diagrama, conectar **P1** y **P3** cada una a un bloque de **envío asincrónico de evento digital**
(manual, bloques Powermeter) y cargar el diagrama en el equipo.

Un broker externo desconecta al equipo de Powermate mientras dure esa configuración.

## 3. Qué accionar, en orden

Anotar la hora de cada paso para poder cruzarla con el archivo.

1. Con la captura corriendo, **reiniciar** el equipo (debería publicar `onoff` y `status`).
2. Cambiar el nombre de una variable del diagrama y volver a cargarlo: `data/add/v1` se publica solo cuando
   cambia el diagrama o sus variables, no al reiniciar.
3. **P1**: 10 pulsos lentos (1 s cerrado, 1 s abierto).
4. **P1**: 10 pulsos rápidos (varios por segundo).
5. **P3**: cerrar 30 s y abrir; repetir 3 veces.
6. Dejarlo sin tocar **12 minutos** (debería aparecer `ka`).
7. Desenchufar la red 2 minutos, accionar P3 durante el corte y reconectar (¿llega lo ocurrido?, ¿con qué
   hora?, ¿publica `datalogger`?).

Cortar con Ctrl+C.

Si no llega ningún mensaje: mirar el archivo `.broker.log` que queda junto a la captura (muestra si el equipo
se conectó o fue rechazado) y revisar que el firewall de la estación permita el puerto 1884 desde la red
local. Si se renombraron los tópicos, repetir con `--topico '#'`.

## 4. Entregar

El archivo `.jsonl` y las horas anotadas. `onoff` puede traer correo, contacto y ubicación cargados en el
equipo: no pegarlo en Issues ni subirlo al repo.

Al terminar, restaurar la configuración MQTT o dejar la definitiva.

La mesa **no** prueba TLS: que el equipo acepte nuestro certificado en el puerto 8883 se verifica aparte.

## 5. Captura remota (equipo ya instalado), solo lectura

Se suscribe con TLS al broker donde el equipo publica hoy, sin tocar el equipo ni visitar la planta. La corre
quien tiene las credenciales; usar solo un acceso propio y permitido por el proveedor del broker.

```bash
.venv/bin/python scripts/captura_banco_automate.py \
  --remoto mqtt.powermeter.com.ar --topico 'auto24v4m/<MAC SIN DOS PUNTOS>/#'
```

- Usuario y clave: los pide por terminal, o se toman de `CAPTURA_MQTT_USUARIO` y `CAPTURA_MQTT_CLAVE`. No van
  como argumento, no se guardan y no se imprimen. Con variables de entorno, no dejarlas en el historial.
- Puerto 8883 por defecto (`--puerto`). Si el broker usa una CA propia, `--ca archivo.pem`. No hay modo sin
  verificar el certificado.
- El tópico debe nombrar el equipo: se rechazan comodines que alcancen a otros.
- El script no publica nada. Usa un identificador de cliente al azar, así no desconecta al equipo.
- Cortar con Ctrl+C. Dejarlo correr con la máquina en producción y anotar el conteo real para comparar.

Límites: solo se ve lo que el equipo publica durante la captura. `data/add` aparece al cambiar el diagrama,
`rt/io` solo mientras alguien tenga abierta la vista en tiempo real, y un broker que no permita una segunda
conexión con las mismas credenciales rechazará la suscripción.
