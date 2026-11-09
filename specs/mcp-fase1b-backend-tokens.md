# Especificación Interna: MCP como Producto — Fase 1-B: Backend de Tokens PAT

- **Fecha:** 2026-11-09
- **Repositorio:** `datamaq-telemetry`
- **Rama:** `feat/mcp-fase1b-backend-tokens-pat`
- **Issue GitHub:** ↗ [datamaq#190](https://github.com/datamaq-automation/datamaq/issues/190)
- **Decisión Rectora:** ↗ [decisions/2026-11-09_modelo-seguridad-y-gobernanza-tokens-mcp.md](file:///home/agustin/proyectos_software/datamaq/decisions/2026-11-09_modelo-seguridad-y-gobernanza-tokens-mcp.md)
- **Contratos Frontend:** ↗ [app-datamaq/src/core/services/tokensMcp.ts](file:///home/agustin/proyectos_software/datamaq/app-datamaq/src/core/services/tokensMcp.ts) y ↗ [app-datamaq/src/core/schemas/integraciones.ts](file:///home/agustin/proyectos_software/datamaq/app-datamaq/src/core/schemas/integraciones.ts)

---

## 1. Objetivo y Contexto

Implementar en el backend de `datamaq-telemetry` la gobernanza integral de Tokens de Acceso Personal (PAT) para el protocolo MCP (Model Context Protocol). Esto permite que los clientes industriales conecten herramientas externas (Claude Desktop, Claude Code, agentes de IA) de forma segura, granular y con trazabilidad de auditoría.

El flujo abarca:
1. Almacenamiento seguro en base de datos MySQL con hash criptográfico SHA-256 (sin almacenar el secreto en texto plano).
2. Generación con prefijo identificador (`dmk_live_<32_bytes_urlsafe>`) y entrega del secreto plano una única vez al crearse.
3. Ciclo de vida completo: creación, listado por usuario, validación de vigencia en tiempo de ejecución, actualización de último uso y revocación lógica inmediata.
4. Autenticación dual (JWT + PAT) en `get_usuario_actual` para resolver peticiones tanto de la app web como de agentes MCP.
5. Blindaje defensivo en `tools/mcp/server.py` con propagación de tokens Bearer, verificación de pertenencia multi-tenant y rate limiting en memoria de 60 req/min por PAT.

---

## 2. Arquitectura de Persistencia y Modelo de Datos

### 2.1 Tabla MySQL `tokens_acceso_personal`
```sql
CREATE TABLE tokens_acceso_personal (
    id VARCHAR(36) NOT NULL PRIMARY KEY,
    usuario_id VARCHAR(36) NOT NULL,
    nombre VARCHAR(100) NOT NULL,
    prefijo VARCHAR(16) NOT NULL,
    token_hash VARCHAR(64) NOT NULL,
    scope VARCHAR(50) NOT NULL DEFAULT 'mcp:read',
    ultimo_uso_en DATETIME NULL,
    expira_en DATETIME NULL,
    revocado_en DATETIME NULL,
    creado_en DATETIME NOT NULL,
    CONSTRAINT fk_tokens_acceso_personal_usuario FOREIGN KEY (usuario_id) REFERENCES users (id) ON DELETE CASCADE,
    INDEX idx_tokens_pat_prefijo_estado (prefijo, revocado_en, expira_en),
    INDEX idx_tokens_pat_usuario (usuario_id)
);
```

### 2.2 Modelo SQLAlchemy ORM
Se crea `src/infrastructure/sqlalchemy/models_tokens_mcp.py` conteniendo `TokenAccesoPersonalModel(Base)` con:
- Tipos de fecha consistentes con UTC (`UtcDateTime` / `ahora_utc`).
- Relación `usuario = relationship("UserModel")`.
- Índices correspondientes.
- Reexportación en `src/infrastructure/sqlalchemy/models.py` y registro en `alembic/env.py`.

### 2.3 Migración Alembic Reversible
- Archivo de migración en `alembic/versions/` con revisión hija de `c1d2e3f4a5b6`.
- `upgrade()`: Creación de la tabla `tokens_acceso_personal` con índices y FK a `users.id`.
- `downgrade()`: Eliminación de la tabla de forma limpia e idempotente.

---

## 3. Capas de Dominio y Aplicación (Clean Architecture)

### 3.1 Dominio (`src/domain/auth/`)
- **Entidad `TokenAccesoPersonal`:**
  - Atributos: `id: str`, `usuario_id: str`, `nombre: str`, `prefijo: str`, `token_hash: str`, `scope: str`, `ultimo_uso_en: datetime | None`, `expira_en: datetime | None`, `revocado_en: datetime | None`, `creado_en: datetime`.
  - Métodos de negocio:
    - `esta_vigente(ahora: datetime | None = None) -> bool`: Retorna `True` si `revocado_en is None` y (`expira_en is None` o `expira_en > ahora`).
    - `revocar(ahora: datetime | None = None) -> None`: Marca `revocado_en`.
    - `registrar_uso(ahora: datetime | None = None) -> None`: Actualiza `ultimo_uso_en`.
- **Puerto `RepositorioTokensMcpPort`:**
  - `guardar(token: TokenAccesoPersonal) -> None`
  - `obtener_por_id(token_id: str) -> TokenAccesoPersonal | None`
  - `buscar_por_prefijo_y_hash(prefijo: str, token_hash: str) -> TokenAccesoPersonal | None`
  - `listar_por_usuario(usuario_id: str) -> list[TokenAccesoPersonal]`
  - `actualizar(token: TokenAccesoPersonal) -> None`

### 3.2 Aplicación (`src/application/`)
- **DTOs (`src/application/dtos/tokens_mcp_dtos.py`):**
  - `CrearTokenMcpRequestDTO(nombre: str)`
  - `CrearTokenMcpResponseDTO(id: str, nombre: str, token_secreto: str, prefijo: str, creado_en: datetime)`
  - `TokenMcpItemDTO(id: str, nombre: str, prefijo: str, creado_en: datetime, ultimo_uso_en: datetime | None, expira_en: datetime | None)`
  - `RevocarTokenMcpResponseDTO(exito: bool, mensaje: str)`
- **Casos de Uso (`src/application/use_cases/tokens_mcp/`):**
  1. `CrearTokenMcpUseCase`:
     - Valida `nombre` (no vacío, máx 100 caracteres).
     - Genera secreto plano `dmk_live_<secrets.token_urlsafe(32)>`.
     - Extrae prefijo (primeros 16 caracteres, ej: `dmk_live_a1b2c3d4`).
     - Calcula hash SHA-256 en hexadecimal del secreto completo.
     - Persiste entidad en repositorio.
     - Retorna DTO con el secreto plano (única exposición).
  2. `ListarTokensMcpUseCase`:
     - Retorna lista de tokens activos/no revocados de un usuario.
  3. `RevocarTokenMcpUseCase`:
     - Verifica pertenencia (`token.usuario_id == usuario_id`). Si no coincide, lanza excepción / 404/403.
     - Marca `revocado_en` y persiste.
  4. `ValidarTokenMcpUseCase`:
     - Recibe secreto entrante `dmk_live_...`.
     - Extrae prefijo y calcula hash SHA-256.
     - Busca en base de datos; si no existe o `not token.esta_vigente()`, retorna `None`.
     - Actualiza `ultimo_uso_en` y retorna tupla `(token, usuario)`.

---

## 4. Infraestructura, API y FastMCP

### 4.1 Router FastAPI (`src/infrastructure/fastapi/routes/tokens_mcp_router.py`)
Montado en `/api/v1/auth/tokens-mcp` protegido con `get_usuario_actual`:
- `GET /`: `ListarTokensMcpUseCase` -> `list[TokenMcpItemDTO]` (200 OK).
- `POST /`: `CrearTokenMcpUseCase` -> `CrearTokenMcpResponseDTO` (201 Created).
- `DELETE /{id}`: `RevocarTokenMcpUseCase` -> `RevocarTokenMcpResponseDTO` (200 OK).

### 4.2 Autenticación Dual en `dependencies.py`
En `get_usuario_actual`:
1. Si `token.startswith("dmk_live_")`:
   - Invoca `ValidarTokenMcpUseCase`.
   - Si no es válido, eleva `HTTPException(401, detail="credenciales_invalidas")`.
   - Emite claims compatibles: `{"sub": usuario.id, "usuario": usuario.usuario, "rol": usuario.rol, "org": usuario.organizacion_id, "scope": token.scope, "tipo": "pat"}`.
2. Si no es PAT, continúa con el flujo existente de JWT (`JwtTokenService`, verificación de rotación, revocación y OAuth).

### 4.3 Servidor FastMCP (`tools/mcp/server.py`)
- **Propagación:** `_resolver_token` y `_ejecutar_peticion` transmiten el token Bearer tal cual hacia la API de DataMaq.
- **Aislamiento Multi-Tenant:** Toda consulta por `planta_id` o `dispositivo_id` verifica previamente que el recurso pertenezca a las plantas autorizadas del usuario del token. Si es ajena, emite `RuntimeError("Error 403 (Acceso denegado): Acceso no autorizado a la planta solicitada.")`.
- **Rate Limit Defensivo:** Mecanismo en memoria con ventana deslizante de 60 segundos limitando a 60 peticiones por token/prefijo.

---

## 5. Estrategia de Pruebas y Gauntlet Local ($0 Tokens)

1. **Tests Unitarios de Dominio y Casos de Uso:**
   - Creación de token PAT, verificación de formato de prefijo y hash SHA-256.
   - Listado filtrado por usuario.
   - Revocación y rechazo de tokens revocados o expirados.
   - Intento de revocación de token ajeno (control de acceso).
2. **Tests Unitarios de Integración de Router:**
   - `GET /api/v1/auth/tokens-mcp` (200 OK).
   - `POST /api/v1/auth/tokens-mcp` (201 Created con secreto plano).
   - `DELETE /api/v1/auth/tokens-mcp/{id}` (200 OK).
   - Acceso con token PAT a endpoints protegidos de la API.
3. **Tests de Servidor FastMCP:**
   - Autenticación vía PAT `dmk_live_...`.
   - Rechazo 403 ante `planta_id` ajena.
   - Excedencia de rate limit (61 peticiones disparando 429).
4. **Gauntlet Pre-Push Completo:**
   - `./scripts/pre-push.sh` 7/7 pasando en limpio.
