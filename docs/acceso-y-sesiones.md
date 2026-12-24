# Acceso y sesiones

Qué puede hacer cada rol: [`roles-y-permisos.md`](roles-y-permisos.md). Las rutas para la app:
[`frontend-integration-guide.md`](frontend-integration-guide.md) §2.

## Sesión

- Cookie `datamaq_token`, `HttpOnly`, sin `Domain` (atada al host de la API), `SameSite=strict` y `Secure` fuera de
  `DEBUG`. Para los orígenes de Cybersyn es `SameSite=None`. Un origen que no está en la lista nunca recibe `None`.
- Un frontend nuevo se habilita agregando su origen a `CORS_ORIGINS`. `*` se rechaza fuera de `DEBUG`. La misma lista
  protege `/ws/live`.
- El JWT se firma con `API_SECRET_KEY`. Para rotarla, la vieja pasa a `API_SECRET_KEY_ANTERIOR`, que solo verifica.
- 5 intentos fallidos en 5 minutos bloquean el inicio de sesión. 30 rutas inexistentes por minuto desde una IP también se
  limitan.

## Aislamiento entre clientes

- Toda ruta con planta pasa por `resolver_planta_permitida` (`planta_ownership.py`), la misma regla que arma
  `GET /auth/me`. Una planta ajena o inexistente responde **404**: no se revela que existe.
- Los medidores, máquinas, alertas y eventos se verifican en `device_ownership.py`.
- Sin organización en el token, un usuario que no es `superadmin` no ve nada.
- La ingesta descarta los datos de un equipo suspendido (`telemetria_descartada_entidad_suspendida`).

## Cambio de contraseña con código

`PATCH /auth/request-password-change-code` y `/auth/confirm-password-change` (`cambio_contrasena.py`).

- Código de 4 dígitos por correo, válido 10 minutos, 5 intentos por código y 5 pedidos cada 10 minutos. Los intentos con
  la contraseña actual equivocada también cuentan. Se guarda solo su HMAC.
- La contraseña nueva exige 8 caracteres, mayúscula, minúscula y dígito. El cambio cierra las demás sesiones.
- Necesita `OTP_HMAC_KEY` en el entorno (16 caracteres o más, distinta de `API_SECRET_KEY`). Sin ella la API arranca,
  pero esas rutas responden 503.

Usar el código, guardar la contraseña, cerrar las sesiones y auditar ocurre en una única transacción: si algo falla, la
contraseña no cambia y el código sigue sirviendo. Si llegan dos pedidos con el mismo código, solo vale el primero.

Límite conocido: la recuperación por correo (`/auth/restablecer-contrasena`) pide solo 8 caracteres.

## Tokens para integraciones (MCP)

`/auth/tokens-mcp` crea tokens personales `dmk_live_…`. El secreto se muestra una sola vez y se guarda su SHA-256. Se
pueden revocar. Valen con el rol vigente de su dueño, y algunas rutas los rechazan (`SinTokenPAT` en `rbac.py`): registros
  del SGC, escritura del SGE y gestión de la propia sesión.

## Errores

Toda respuesta lleva `X-Request-ID`; el mismo valor está en el log. Los 5xx se registran como `error_interno`, los de
negocio como `error_negocio` y las rutas inexistentes como `ruta_no_encontrada`. Las claves se tapan en el log.

## Límites delante de la API

Además de los límites de la aplicación, nginx acepta por IP hasta 10 intentos de entrada por minuto y 3 pedidos de
recuperación de contraseña, y responde 429 al resto. fail2ban (`nginx-429`) bloquea por una hora a la IP que insiste. Se
configura en la VPS, no en este repo (`0-datamaq-orquestador#196` y `#228`).
