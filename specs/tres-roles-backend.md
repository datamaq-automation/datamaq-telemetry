# Spec: rol `admin` y restricción de costos en el backend
> **Estado:** implementada, pendiente de activación · **Fecha:** 2026-12-23 · **Issue:** `datamaq-automation/0-datamaq-orquestador#318`
> Copia del bloque del repo padre (`specs/tres-roles-backend.md`), con las secciones 2 a 6 completadas acá.

## 1. Objetivo y Contexto
**Objetivo:** que `admin` sea un rol válido, limitado a su organización y sus plantas, y que el `operador` no reciba
facturas ni importes por ningún canal cuando la variable esté encendida.

**Alcance:**
- Rol `admin` en el dominio, los DTO, los guards y la matriz de roles. Permiso nuevo para leer costos: lo tienen
  `admin` y `superadmin`; el `operador`, solo con la variable apagada.
- Con la variable encendida, 403 al `operador` en las rutas dedicadas a facturas y costos, y en el asistente.
- En las respuestas mixtas (técnicas con algún importe), los importes no llegan al `operador`; el resto no cambia.
- La misma regla en MCP, con PAT y con OAuth: manda el rol del usuario, no el del token.
- `admin` sin organización: sin acceso (falla cerrado).

**Fuera de alcance:** asignar gerentes, gestión de usuarios por el cliente, filtrar costos dentro del asistente, deploy.

**Certezas verificadas en este repo:**
- `src/domain/auth/rbac.py:21` y `src/application/dtos/auth_dto.py:10` solo aceptan `superadmin` y `operador`.
- `src/infrastructure/fastapi/dependencies.py:196` (`requiere_rol_escritura`) hoy rechaza a `admin`.
- `ROLES_ESCRITURA_SGE_PERMITIDOS` (`rbac.py:257`) ya incluye `admin`: queda de antes, revisar que sea coherente.
- `users.role` es `String(20)`: a confirmar por la hija si hace falta migración; no se vio un CHECK sobre esa columna.
- `scripts/seed_admin.py:41` crea un usuario con rol `admin` y sin pasar organización. Con el rol vigente pasaría a ser
  un gerente sin organización: corregirlo. `scripts/seed_cliente.py:90` todavía ofrece roles retirados.
- Rutas dedicadas: `/api/v1/facturas/parsear-pdf`, `/api/v1/facturas/generar-informe`,
  `/api/v1/sge/plantas/{id}/facturas-distribuidora`, `/api/v1/sge/plantas/{id}/costo-estimado`.
- Importes en otras respuestas: `analitica_dto.py` (`penalizacion_estimada_ars`, `ahorro_anual_estimado_ars`,
  `costo_actual_anual_ars`, `costo_optimizado_anual_ars`), servidas por `analitica_router.py`. La lista puede no estar
  completa: la hija hace el inventario final sobre el OpenAPI y las exportaciones.
- MCP: `tools/mcp/server.py` tiene 11 `@mcp.tool()`; no se revisó cuáles devuelven importes.

**Ya hecho por el padre (no repetir):** nada en este repo.

## 2. Dominio & Puertos
- `rbac.py`: `admin` en `ROLES_VALIDOS`; `PERMISO_COSTOS_LEER`; `POLITICA_COSTOS`. `ROLES_ESCRITURA_SGE_PERMITIDOS` ya
  incluía `admin` y queda coherente.
- `services.py`: `ROLES_SIN_PLANTAS_POR_DEFECTO` (`operador` y `admin`): sin plantas asignadas no ven ninguna.
- Sin puertos nuevos: el rol vigente sale de `RepositorioUsuariosPort.obtener_por_id`.
- Sin migración: `users.role` es `String(20)`, sin CHECK ni ENUM.

## 3. Casos de Uso & DTOs
- `RolUsuario` suma `admin`. `PlanResponseDTO.precio_mensual_ars` admite `null`.
- Los casos de uso no cambian: el control está en la entrada (`src/infrastructure/fastapi/acceso_costos.py`).
- `requiere_rol_admin` se eliminó: era idéntico a `requiere_rol_superadmin` y el nombre sugería el rol nuevo.
- Inventario completo de importes y comportamiento de cada ruta: `docs/roles-y-costos.md`.

## 4. Matriz de Pruebas
`tests/integration/test_roles_y_costos_api.py`: tres roles por cada ruta con importes, con el interruptor apagado y
encendido; JWT, OAuth y PAT; MCP; WebSocket; aislamiento de `admin` ante otra organización y otra planta; cambio de rol
con el token ya emitido; falla de la base; y una red de seguridad sobre el OpenAPI.

## Orden de activación
Corregido el 2026-12-23: verificar que no haya cuentas `admin`, backend con el bloqueo apagado, app con las vistas
apagadas, gerentes con sus plantas, vistas, bloqueo. La app publicada (`a880a8f`) cierra la sesión de un `admin`, así que
no se asigna ninguno antes de publicarla. Pasos, vuelta atrás y validación en staging: `docs/roles-y-costos.md`.

## 5. Commits
Rol en el dominio y los guards; bloqueo de costos; scripts; documentación.

## 6. Criterios del Gauntlet
`APP_ENV=test ./scripts/gauntlet.sh` en verde y CI del PR en verde.
