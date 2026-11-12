# Especificación: Paquete H1-A — Hardening de Autenticación y Comunicaciones (datamaq-telemetry)

- **Fecha:** 2026-11-09
- **Repositorio Destino:** `datamaq-telemetry`
- **Rama Temática Obligatoria:** `fix/issue-178-hardening-auth-email` (creada desde `origin/develop`)
- **Issues GitHub Vinculados:**
  - ↗ [datamaq#178](https://github.com/datamaq-automation/datamaq/issues/178) (Y1–Y4: SameSite por Origin, rate limit 404, race condition OTP, anti-replay TOTP)
  - ↗ [datamaq#179](https://github.com/datamaq-automation/datamaq/issues/179) (Y5: STARTTLS por defecto / SMTP_TLS seguro)
  - ↗ [datamaq#182](https://github.com/datamaq-automation/datamaq/issues/182) (Y6: HTML sanitizado/escapado en correos de recuperación y alertas)
- **Decisión Vinculada:** ↗ [decisions/2026-11-09_estrategia-ciclo-post-tarifas-hardening-antes-de-cbm.md](file:///home/agustin/proyectos_software/datamaq/decisions/2026-11-09_estrategia-ciclo-post-tarifas-hardening-antes-de-cbm.md)

---

## 1. Objetivo y Contexto

Resolver de forma atómica y quirúrgica los seis hallazgos de seguridad 🟡 (Y1 a Y6) identificados en la revisión de Capas 4 y 5 de `datamaq-telemetry`, blindando la capa de autenticación, transporte de tokens y envío de notificaciones críticas antes de incorporar nuevos subsistemas.

### Alcance Específico:
1. **Y1 (SameSite dinámico por Origin):** Asegurar que las cookies de sesión se emitan con `SameSite=Lax` o `SameSite=Strict` validando el header `Origin` contra la lista de dominios permitidos (`CORS_ORIGINS`), previniendo ataques CSRF.
2. **Y2 (Rate limit contra enumeración 404):** Garantizar que las rutas inexistentes o peticiones anómalas que devuelven 404 computen efectivamente en la ventana de limitación de tasa por IP/cliente sin poder resetearse intercalando peticiones 2xx ni evadirse con encabezados espurios.
3. **Y3 (Race condition en OTP):** Invalidar atómicamente el código OTP de validación o contabilizar intentos con locking pesimista / atomic updates en la base de datos para neutralizar condiciones de carrera en ráfagas paralelas.
4. **Y4 (Anti-replay en TOTP):** Almacenar y verificar la ventana temporal o el timestamp del último código TOTP consumido exitosamente para rechazar intentos inmediatos de reutilización dentro de la ventana de validez.
5. **Y5 (SMTP_TLS seguro):** Configurar en Settings `SMTP_TLS=True` por defecto, garantizando cifrado en tránsito vía STARTTLS para el transporte de correos y credenciales.
6. **Y6 (HTML sanitizado en email):** Escapar con `html.escape()` todas las variables interpoladas dinámicamente en los templates HTML de correos de recuperación y alertas críticas.

---

## 2. Dominio y Puertos

1. **Y1 — Cookies de Autenticación (`src/infrastructure/fastapi/auth_cookies.py`):**
   - La función `resolver_politica_cookie(request, settings)` debe verificar si el `Origin` o `Referer` pertenece a los orígenes autorizados explícitamente configurados (`settings.CORS_ORIGINS` y `ORIGENES_CORS_CYBERSYN`).
   - Si no hay `request` o el origen no es cross-site autorizado, retornar `(settings.AUTH_COOKIE_SAMESITE, settings.auth_cookie_secure)`.
   - Si el origen es cross-site y no está en la lista blanca, nunca degradar a `SameSite=None`.

2. **Y2 — Middleware Rate Limit 404 (`src/infrastructure/fastapi/seguridad_rutas.py`):**
   - Eliminar `_limpiar_exito` ante respuestas exitosas (`status_code < 400`), evitando que un atacante limpie el historial de escaneo intercalando peticiones a endpoints válidos (ej. `/health`).
   - Blindar `_es_peticion_autenticada` para que no baste la presencia superficial de un token corrupto o inventado para evadir el rate limit.

3. **Y3 — Concurrencia y Atomicidad en OTP (`src/infrastructure/sqlalchemy/repositories/cambio_contrasena_repository.py`):**
   - En `registrar_intento_fallido`, utilizar `with_for_update()` o una sentencia atómica `update` sobre la fila correspondiente para garantizar que peticiones concurrentes incrementen el contador sin pérdidas por condición de carrera.
   - En `consumir`, asegurar que la actualización del campo `consumido_en` sea atómica e idempotente.

4. **Y4 — Anti-Replay TOTP (`src/domain/auth/ports.py` y `src/infrastructure/auth/totp_service.py`):**
   - Extender el servicio de verificación TOTP para admitir la validación de ventana temporal consumida o proveer `verificar_y_obtener_ventana(secreto, codigo)` que retorne el índice de paso temporal (`timecode`).
   - En el caso de uso `Verificar2FAUseCase` (`src/application/use_cases/gestionar_2fa.py`) y en la entidad `Usuario`, registrar el último paso o ventana consumida (`totp_last_window` o equivalente) para impedir reutilizar el mismo código dentro de los 30-90 segundos de validez.

5. **Y5 — STARTTLS Seguro (`src/infrastructure/settings/config.py`):**
   - Modificar el valor por defecto de `SMTP_TLS: bool = True`.
   - Validar que en entornos no-test se alerte o exija TLS activo.

6. **Y6 — Sanitización de Correos (`src/infrastructure/auth/email_service.py`):**
   - Aplicar `html.escape` a todos los datos dinámicos inyectados en HTML (`enlace_restablecimiento`, `dispositivo.nombre`, `alerta.mensaje`, `alerta.tipo_alerta`, `fase`, `medido`, `umbral`).

---

## 3. Casos de Uso y DTOs

- **`Verificar2FAUseCase` (`src/application/use_cases/gestionar_2fa.py`):**
  - Integra validación anti-replay: si el código es válido pero coincide con la ventana ya registrada para el usuario, se rechaza con `Codigo2FAInvalidoError`.
- **`CambiarContrasenaUseCase` (`src/application/use_cases/cambio_contrasena.py`):**
  - Utiliza el repositorio con incremento atómico de intentos fallidos.
- **DTOs:**
  - Mantener compatibilidad retroactiva completa en esquemas de API y contratos existentes.

---

## 4. Matriz de Pruebas (TDD)

1. **`test_auth_cookies.py` (Nuevo):**
   - Validar que `resolver_politica_cookie` retorna `Strict`/`Lax` para orígenes nativos y orígenes no autorizados.
   - Validar que solo para orígenes explícitamente autorizados en Cybersyn se otorga `None` con `Secure=True`.
2. **`test_seguridad_rutas.py`:**
   - Test unitario: ráfaga de 404 alternada con peticiones 200 no resetea el contador de 404 y bloquea tras alcanzar `RATE_LIMIT_404_MAX_INTENTOS`.
3. **`test_cambio_contrasena_concurrencia.py` (Nuevo):**
   - Test unitario que simula intentos concurrentes verificando que el incremento de intentos fallidos es atómico y no se pierden cuentas bajo colisión.
4. **`test_totp_anti_replay.py` (Nuevo):**
   - Test unitario: mismo código TOTP válido presentado dos veces en la misma ventana de 30s es rechazado en la segunda oportunidad.
5. **`test_settings_smtp.py` (o en `test_settings_config.py`):**
   - Test unitario certificando `Settings.SMTP_TLS == True` por defecto.
6. **`test_email_sanitizacion.py` (Nuevo):**
   - Test unitario: strings con tags HTML (`<script>`, `<img onerror=...>`, `<b>`) inyectados en alertas o recuperación se renderizan como entidades escapadas (`&lt;script&gt;`, etc.) en el cuerpo HTML del correo.

---

## 5. Criterios del Gauntlet y Aceptación

- `ruff check --fix . && ruff format .` limpios (0 errores).
- `pyright` en 0 errores, 0 warnings.
- Cobertura de tests unitarios $\ge 85\%$.
- Tests de integración pasando al 100%.
- Reglas de Clean Architecture y límites de tamaño (`verify_code_size.py`) respetados (métodos $\le 75$ líneas).
