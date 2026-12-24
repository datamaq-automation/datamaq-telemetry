# Índice de la documentación

`docs/` explica cómo funciona y cómo se opera hoy. Lo que se está construyendo está en [`specs/`](../specs), las decisiones
en `decisions/` del repo orquestador y lo pendiente en Issues. Las reglas están en [`CONTRIBUTING.md`](../CONTRIBUTING.md).

## Para integrar la app

| Pregunta | Documento |
|---|---|
| ¿Cómo se usa la API desde la app? | [`frontend-integration-guide.md`](frontend-integration-guide.md) |
| ¿Cómo se entra y cuánto dura una sesión? | [`acceso-y-sesiones.md`](acceso-y-sesiones.md) |
| ¿Qué puede hacer cada rol? | [`roles-y-permisos.md`](roles-y-permisos.md), con el anexo generado [`matriz-roles-permisos.md`](matriz-roles-permisos.md) |
| ¿Cómo llegan los datos en vivo? | [`tiempo-real.md`](tiempo-real.md) |

## Medición y análisis

| Pregunta | Documento |
|---|---|
| ¿Qué históricos hay y cuánto se guardan? | [`historicos-de-telemetria.md`](historicos-de-telemetria.md) |
| ¿Cuándo se abre y se cierra una alerta? | [`alertas.md`](alertas.md) |
| ¿Cómo se detecta un transformador de corriente mal conectado? | [`deteccion-anomalias-fases-y-polaridad.md`](deteccion-anomalias-fases-y-polaridad.md) |
| ¿Cómo se usa el diagnóstico de la instalación de TI? | [`diagnostico_ti.md`](diagnostico_ti.md) |
| ¿Cómo se separa el consumo por carga? | [`desagregacion-cargas-nilm.md`](desagregacion-cargas-nilm.md) |
| ¿Cómo se infiere si una máquina está en marcha? | [`disponibilidad-maquina-diseno-conceptual.md`](disponibilidad-maquina-diseno-conceptual.md) |
| ¿De dónde salen las facturas y el costo estimado? | [`facturas-y-costo-estimado.md`](facturas-y-costo-estimado.md) |
| ¿Cómo se lee una factura escaneada? | [`ocr-fallback-facturas.md`](ocr-fallback-facturas.md) y su prueba, [`validacion-ocr-facturas-reales.md`](validacion-ocr-facturas-reales.md) |
| ¿Qué pide ISO 50001 y qué falta? | [`auditoria-gap-iso50001.md`](auditoria-gap-iso50001.md) |
| ¿Cómo se cargan los registros del SGC? | [`registros-sgc.md`](registros-sgc.md) |

## Equipos

| Pregunta | Documento |
|---|---|
| ¿Qué mensajes manda cada equipo? | [`powermeter_mqtt_protocol.md`](powermeter_mqtt_protocol.md) |
| ¿Cómo se configura un medidor? | [`provisioning_guide.md`](provisioning_guide.md) |
| ¿Cómo se integra el autómata Automate? | [`integracion-automate-plc.md`](integracion-automate-plc.md) |
| ¿Cómo se capturan sus mensajes en el banco? | [`captura_banco_automate.md`](captura_banco_automate.md) |

## Arquitectura

| Pregunta | Documento |
|---|---|
| ¿Cómo viaja un mensaje hasta la base? | [`arquitectura-puertos-y-flujo-mqtt.md`](arquitectura-puertos-y-flujo-mqtt.md) |
| ¿Cómo se organizan empresa, planta y medidor? | [`arquitectura-sge-isa95.md`](arquitectura-sge-isa95.md) |
| ¿Qué tablas hay? | [`database_erd.md`](database_erd.md) (generado) |
| ¿Por qué no hay Redis? | [`adr-001-no-redis-cache.md`](adr-001-no-redis-cache.md) |
| ¿Qué dio el piloto de pruebas de mutación? | [`piloto_mutation_testing.md`](piloto_mutation_testing.md) (generado) |

## Operación

| Pregunta | Documento |
|---|---|
| ¿Cómo se publica y se vuelve atrás? | [`deploy.md`](deploy.md) |
| ¿Cómo se opera el proceso NILM en la VPS? | [`runbook-nilm-vps.md`](runbook-nilm-vps.md) |
| ¿Cómo se respalda la base? | [`seguridad/respaldos.md`](seguridad/respaldos.md) |
| ¿Cómo se evita que `src/` quede sin lectura? | [`ops/src-permisos-drop-in.md`](ops/src-permisos-drop-in.md) |
| ¿Qué se pidió para proteger el perímetro? | [`informe-delegacion-devops-ciberdefensa.md`](informe-delegacion-devops-ciberdefensa.md) (falta confirmar qué se aplicó) |

Los documentos con datos de clientes o de la infraestructura (entornos, conectividad, topología) están en el repo privado.
