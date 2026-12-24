# Roles y permisos

Documento único sobre roles. Decisión 2026-12-23 (tres roles con vistas propias), Issue `0-datamaq-orquestador#318`.
**Estado:** en el código; falta activarlo en producción (ver «Orden de activación»).

Qué rol pasa en cada ruta: [`matriz-roles-permisos.md`](matriz-roles-permisos.md), anexo que se genera desde el código con
`scripts/generate_matriz_roles.py`. Las reglas están en `src/domain/auth/rbac.py`; los tres roles, en `RolUsuario`
(`src/application/dtos/auth_dto.py`). Los roles `invitado`, `invitado_global`, `auditor`, `mantenimiento` e `ingeniero` ya
no existen.

| Rol | Nombre en pantalla | Alcance | Facturas e importes |
|---|---|---|---|
| `superadmin` | DataMaq | Todas las organizaciones | Sí |
| `admin` | Gerente o dueño | Su organización, solo las plantas asignadas | Sí |
| `operador` | Técnico de mantenimiento | Su organización, solo las plantas asignadas | No, con el bloqueo encendido |

- `admin` tiene los permisos del `operador` más `costos:leer`. No administra usuarios: eso es de `superadmin`.
- Cambiar un rol, asignar plantas, dar de alta o de baja un usuario y purgar datos: solo `superadmin`.
- La organización sale del token. Las plantas, de la asignación de cada usuario (`planta_ownership.py`). Una planta ajena
  responde 404.
- Un `admin` sin plantas asignadas, o sin organización, no ve ninguna planta (igual que el `operador`).

## El interruptor

`COSTOS_BLOQUEADOS_A_OPERADOR` (apagado por defecto). Apagado, nada cambia para nadie. Encendido, quien no tenga
`costos:leer`:

| Qué recibe | Dónde |
|---|---|
| 403 | `/api/v1/facturas/*`, `/api/v1/sge/plantas/{id}/facturas-distribuidora`, `/api/v1/sge/plantas/{id}/costo-estimado`, `/api/v1/analitica/optimizacion-csc/{id}` |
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

## Orden de activación (cada paso en producción lo autoriza el dueño)

No saltear el paso 2. La app publicada el 2026-12-06 (`a880a8f`) solo reconoce `superadmin` y `operador`: a cualquier
otro rol le cierra la sesión, así que un gerente asignado antes no podría entrar.

0. **Solo lectura.** Comprobar en producción que no quede una cuenta vieja con rol `admin`. Esperado: 0.
   ```sql
   SELECT COUNT(*) FROM users WHERE role = 'admin';
   ```
1. Publicar el backend con `COSTOS_BLOQUEADOS_A_OPERADOR` apagado. No hay migración: `users.role` es `String(20)`, sin
   restricción de valores.
2. Publicar `app-datamaq` con `VITE_FEATURE_VISTAS_POR_ROL` apagado.
3. Asignar cada gerente con `PATCH /api/v1/usuarios/{id}/rol` y sus plantas con `PUT /api/v1/usuarios/{id}/plantas`. Sin
   plantas no ve ninguna. Después tiene que volver a iniciar sesión.
4. Encender `VITE_FEATURE_VISTAS_POR_ROL` en la app.
5. Encender `COSTOS_BLOQUEADOS_A_OPERADOR` y reiniciar el servicio.

## Vuelta atrás

- **Solo el bloqueo:** apagar `COSTOS_BLOQUEADOS_A_OPERADOR` y reiniciar.
- **Todo el backend**, a `v2026.12.22`: es solo código, sin tocar la base (`docs/deploy.md` §4). Si ya hay gerentes,
  **primero** devolverlos a `operador` con `PATCH /api/v1/usuarios/{id}/rol`, por dos motivos:
  - el código anterior no reconoce `admin`: `/auth/me` lo rechaza y no puede escribir;
  - no le aplica la regla de «sin plantas asignadas, ninguna»: un `admin` sin plantas vería toda su organización.
- **Solo la app**, a una versión sin `admin`: también hay que devolverlos antes, porque no podrían entrar.

## Validación en staging

Lista para ejecutar con autorización del dueño; **no se ejecutó**. Todo va contra `https://api-dev.datamaq.com.ar`.

**Antes de cualquier paso marcado «Escribe»,** quien opera la VPS confirma dos cosas:

- Que staging no usa la base de producción. Si la usa, esos pasos no se hacen.
- Si `API_SOLO_LECTURA` está encendido. En ese caso la API rechaza todo lo que no sea lectura con un 403 que dice «api de
  solo lectura»: no confundirlo con el 403 del bloqueo de costos, que dice `forbidden`.

Hacen falta tres usuarios de prueba de una misma organización (`operador`, `admin` y uno para dar de baja) y un
`superadmin`. `$OP`, `$AD` y `$SA` son sus tokens; no pegarlos en Issues ni documentos.

```bash
API=https://api-dev.datamaq.com.ar
codigo() { curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer $1" "$API$2"; }
```

| # | Tipo | Paso | Esperado |
|---|---|---|---|
| 1 | Escribe (despliega) | `gh workflow run deploy-staging.yml -R datamaq-automation/datamaq-telemetry --ref develop` | Run en verde y `/health/ready` 200 |
| 2 | Solo lectura | `curl -s -o /dev/null -w "%{http_code}\n" $API/health/ready` | 200 |
| 3 | Escribe (auditoría) | Iniciar sesión como `operador` en `app-dev` y dejar la vista en vivo abierta 2 minutos | Datos continuos, sin cortes ni cierre de sesión |
| 4 | Solo lectura | `codigo "$OP" "/api/v1/sge/plantas/$PLANTA/costo-estimado"`, con el bloqueo apagado | 200, igual que antes |
| 5 | Escribe (base) | Con la vista en vivo del usuario de baja abierta: `curl -X DELETE -H "Authorization: Bearer $SA" $API/api/v1/usuarios/$ID_BAJA` | La vista se corta en unos 25 s, pide iniciar sesión y no reconecta |
| 6 | Escribe (base) | `curl -X PATCH -H "Authorization: Bearer $SA" -H "Content-Type: application/json" -d '{"rol":"admin"}' $API/api/v1/usuarios/$ID_ADMIN/rol` | 200 |
| 7 | Escribe (base) | `curl -X PUT -H "Authorization: Bearer $SA" -H "Content-Type: application/json" -d "{\"plantas\":[{\"planta_id\":\"$PLANTA\"}]}" $API/api/v1/usuarios/$ID_ADMIN/plantas` | 200 |
| 8 | Escribe (auditoría) | Iniciar sesión como `admin` con la app de `develop`; `app-dev` sirve `main` y lo rechazaría | Entra y ve solo su planta |
| 9 | Solo lectura | `codigo "$AD" "/api/v1/sge/plantas/$PLANTA_AJENA/costo-estimado"` | 404 |
| 10 | Escribe (configuración) | Encender `COSTOS_BLOQUEADOS_A_OPERADOR` en staging y reiniciar `datamaq-telemetry-dev` | `/health/ready` 200 |
| 11 | Solo lectura | `for r in facturas-distribuidora costo-estimado; do codigo "$OP" "/api/v1/sge/plantas/$PLANTA/$r"; codigo "$AD" "/api/v1/sge/plantas/$PLANTA/$r"; done` | 403 y 200, en las dos rutas |
| 12 | Solo lectura | `codigo "$OP" "/api/v1/analitica/optimizacion-csc/$PLANTA"` | 403 |
| 13 | Solo lectura | `curl -s -H "Authorization: Bearer $OP" "$API/api/v1/telemetria/latest/$DISPOSITIVO"` | 200, con los datos técnicos y `penalizacion_estimada_ars` en `null` |
| 14 | Solo lectura | Por MCP, con un token del operador: `datamaq_consultar_facturas_distribuidora` y `datamaq_consultar_calidad_enre628` | Error 403; y `recargo_proyectado_ars` en `null` |
| 15 | Solo lectura | `ssh vps "journalctl -u datamaq-telemetry-dev.service --since '1 hour ago' --no-pager" \| grep -E "ws_cliente_autenticado_sin_claims\|sesion_no_verificable\|acceso_costos_rol_no_resuelto"` | Sin líneas |
| 16 | Escribe (base y configuración) | Apagar el bloqueo, reiniciar y devolver al usuario `admin` a `operador` | Staging queda como estaba |

Crear los usuarios de prueba y el token de MCP también escribe en la base. Las lecturas del `superadmin` sobre una
organización dejan registro de auditoría: por eso las de solo lectura usan `operador` y `admin`.
