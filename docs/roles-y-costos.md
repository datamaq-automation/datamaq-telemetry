# Roles de usuario y acceso a costos

Issue `0-datamaq-orquestador#318`, decisión 2026-12-23 (tres roles con vistas propias).

| Rol | Nombre en pantalla | Alcance | Facturas e importes |
|---|---|---|---|
| `superadmin` | DataMaq | Todas las organizaciones | Sí |
| `admin` | Gerente o dueño | Su organización, solo las plantas asignadas | Sí |
| `operador` | Técnico de mantenimiento | Su organización, solo las plantas asignadas | No, con el bloqueo encendido |

- `admin` tiene los permisos del `operador` más `costos:leer`. No administra usuarios: eso es de `superadmin`.
- Un `admin` sin plantas asignadas, o sin organización, no ve ninguna planta (igual que el `operador`).

## El interruptor

`COSTOS_BLOQUEADOS_A_OPERADOR` (apagado por defecto). Apagado, nada cambia para nadie. Encendido, quien no tenga
`costos:leer`:

| Qué recibe | Dónde |
|---|---|
| 403 | `/api/v1/facturas/*`, `/api/v1/sge/plantas/{id}/facturas-distribuidora`, `/api/v1/sge/plantas/{id}/costo-estimado`, `/api/v1/analitica/optimizacion-csc/{id}`, `/api/v1/asistente/preguntar` |
| La respuesta completa, con el importe en `null` | `/api/v1/telemetria/latest/{id}`, `/api/v1/telemetria/instantaneous/{id}`, `/api/v1/analitica/penalizaciones/planta`, `/api/v1/planes`, eventos de `/ws/live` |

El MCP llama a la API con el token del usuario, por PAT u OAuth, así que recibe lo mismo. En
`datamaq_consultar_calidad_enre628`, `recargo_proyectado_ars` es `null` cuando no hay importe (antes daba 0.0).

Revisados y sin importes: `/analitica/consumo-periodo` (solo el nombre de la tarifa), `/analitica/banco-capacitores`,
las exportaciones CSV y `ahorros-cusum` (kWh). `datamaq_auditar_balance_factura` solo suma cifras que escribe el usuario.

`test_todo_endpoint_con_importes_esta_cubierto` falla si aparece un endpoint nuevo con un campo `*_ars` o `*Ars`.

## Cuándo se aplica un cambio de rol

- **Costos, por HTTP y MCP:** de inmediato. Con el interruptor encendido se consulta el rol guardado en la base.
- **Costos y plantas por WebSocket:** en el siguiente latido (unos 25 s), sin reconectar.
- **Todo lo demás, incluido el rol que muestra `/auth/me`:** al volver a iniciar sesión, porque va en el token. Con PAT
  es inmediato.

## Orden de activación (lo autoriza el dueño)

1. Antes de publicar, comprobar que no quede una cuenta vieja con rol `admin` (solo lectura). Esperado: 0.
   ```sql
   SELECT COUNT(*) FROM users WHERE role = 'admin';
   ```
2. Publicar con el interruptor apagado. No hay migración: `users.role` es `String(20)`, sin restricción de valores.
3. Asignar los gerentes con `PATCH /api/v1/usuarios/{id}/rol` y sus plantas con `PUT /api/v1/usuarios/{id}/plantas`.
4. Pedirles que vuelvan a iniciar sesión y encender las vistas por rol del frontend.
5. Encender `COSTOS_BLOQUEADOS_A_OPERADOR` y reiniciar el servicio.

Para volver atrás: apagar el interruptor y reiniciar.
