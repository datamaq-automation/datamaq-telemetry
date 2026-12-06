-- scripts/sql/anonimizar_staging.sql
-- Anonimización determinista y no reversible de producción -> staging (#407, Opción A).
-- Requiere @anon_salt seteado por scripts/refrescar_staging.sh (fallback efímero si se corre aislado).

SET @anon_salt = COALESCE(@anon_salt, SHA2(UUID(), 256));

-- 1. Usuarios: credenciales, 2FA y sesiones
UPDATE users
SET
    username = CONCAT('user_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|', username), 256), 1, 16), '@staging.invalid'),
    password_hash = CONCAT('$anon$', SHA2(CONCAT(@anon_salt, '|pw|', id), 256)),
    totp_secret = NULL,
    totp_enabled = 0,
    totp_backup_codes = NULL,
    totp_last_window = NULL,
    sesiones_revocadas_antes_de = NOW();

-- 2. Dispositivos confiables y validaciones de cambio de contraseña
UPDATE dispositivos_confiables
SET
    token_hash = SHA2(CONCAT(@anon_salt, '|devconf|', token_hash), 256),
    nombre_dispositivo = CASE
        WHEN nombre_dispositivo IS NOT NULL
        THEN CONCAT('dev_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|', nombre_dispositivo), 256), 1, 12))
        ELSE NULL
    END,
    user_agent = 'staging-anon',
    ip_origen = CASE
        WHEN ip_origen = '' THEN ''
        ELSE CONCAT(
            '10.',
            MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|ip|', ip_origen), 256), 1, 4), 16, 10), 254) + 1,
            '.',
            MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|ip|', ip_origen), 256), 5, 4), 16, 10), 254) + 1,
            '.1'
        )
    END,
    revocado = 1;

UPDATE cambio_contrasena_validaciones
SET
    codigo_hash = SHA2(CONCAT(@anon_salt, '|ccv|', id, '|', codigo_hash), 256),
    consumido_en = COALESCE(consumido_en, NOW());

-- 3. Tokens PAT de MCP y OAuth 2.0
UPDATE tokens_acceso_personal
SET
    nombre = CONCAT('pat_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|patn|', nombre), 256), 1, 12)),
    prefijo = CONCAT('dmk_anon_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|patp|', id), 256), 1, 7)),
    token_hash = SHA2(CONCAT(@anon_salt, '|path|', token_hash), 256),
    revocado_en = COALESCE(revocado_en, NOW());

UPDATE oauth_clients
SET
    client_id = CONCAT('anon_cli_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|ocid|', client_id), 256), 1, 16)),
    client_name = CONCAT('Cliente_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|ocnm|', client_name), 256), 1, 12)),
    redirect_uris = 'https://staging.invalid/oauth/callback';

UPDATE oauth_codes
SET
    code_hash = SHA2(CONCAT(@anon_salt, '|ocode|', code_hash), 256),
    client_id = CONCAT('anon_cli_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|ocid|', client_id), 256), 1, 16)),
    redirect_uri = 'https://staging.invalid/oauth/callback',
    code_challenge = SHA2(CONCAT(@anon_salt, '|ochal|', code_challenge), 256),
    used = 1;

UPDATE oauth_refresh_tokens
SET
    token_hash = SHA2(CONCAT(@anon_salt, '|oref|', token_hash), 256),
    client_id = CONCAT('anon_cli_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|ocid|', client_id), 256), 1, 16)),
    revoked_at = COALESCE(revoked_at, NOW());

-- 4. Organizaciones y plantas (contactos, dirección, latitud/longitud)
UPDATE organizations
SET
    nombre = CASE
        WHEN nombre IS NOT NULL
        THEN CONCAT('Org_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|org|', nombre), 256), 1, 12))
        ELSE NULL
    END,
    cuit = CASE
        WHEN cuit IS NOT NULL
        THEN CONCAT('99', LPAD(MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|cuit|', cuit), 256), 1, 12), 16, 10), 1000000000), 9, '0'))
        ELSE NULL
    END,
    email_contacto = CASE
        WHEN email_contacto IS NOT NULL
        THEN CONCAT('contacto_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|email|', email_contacto), 256), 1, 12), '@staging.invalid')
        ELSE NULL
    END,
    telefono_contacto = CASE
        WHEN telefono_contacto IS NOT NULL
        THEN CONCAT('+5400', LPAD(MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|tel|', telefono_contacto), 256), 1, 10), 16, 10), 100000000), 8, '0'))
        ELSE NULL
    END;

UPDATE facilities
SET
    name = CONCAT('Planta_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|fac|', name), 256), 1, 12)),
    address = CASE
        WHEN address IS NOT NULL
        THEN CONCAT('Direccion_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|addr|', address), 256), 1, 12))
        ELSE NULL
    END,
    latitude = CASE
        WHEN latitude IS NOT NULL
        THEN ROUND(-34.0 - (MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|lat|', id), 256), 1, 6), 16, 10), 10000) / 100000.0), 6)
        ELSE NULL
    END,
    longitude = CASE
        WHEN longitude IS NOT NULL
        THEN ROUND(-58.0 - (MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|lon|', id), 256), 1, 6), 16, 10), 10000) / 100000.0), 6)
        ELSE NULL
    END,
    layout_svg_url = CASE
        WHEN layout_svg_url IS NOT NULL
        THEN CONCAT('/anon/layout_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|svg|', layout_svg_url), 256), 1, 12), '.svg')
        ELSE NULL
    END;

-- 5. Dispositivos: se preservan id y device_uid (FKs y topología YAML); se anonimizan nombres/ubicación/serie
UPDATE devices
SET
    name = CONCAT('Medidor_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|devn|', id), 256), 1, 10)),
    tag_location = CASE
        WHEN tag_location IS NOT NULL
        THEN CONCAT('Loc_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|tag|', tag_location), 256), 1, 10))
        ELSE NULL
    END,
    serial_number = CASE
        WHEN serial_number IS NOT NULL
        THEN CONCAT('SN_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|sn|', serial_number), 256), 1, 12))
        ELSE NULL
    END;

-- 6. Facturas y parámetros regulatorios (rutas en fuente_archivo sin copiar PDFs)
UPDATE tarifa_capacidad
SET fuente_archivo = CONCAT('anon/', SUBSTRING(SHA2(CONCAT(@anon_salt, '|fa|', fuente_archivo), 256), 1, 16), '.pdf');

UPDATE factura_verificada
SET fuente_archivo = CONCAT('anon/', SUBSTRING(SHA2(CONCAT(@anon_salt, '|fa|', fuente_archivo), 256), 1, 16), '.pdf');

UPDATE parametro_regulatorio
SET fuente_archivo = CONCAT('anon/', SUBSTRING(SHA2(CONCAT(@anon_salt, '|fa|', fuente_archivo), 256), 1, 16), '.pdf');

UPDATE facturas_distribuidora
SET
    numero_liquidacion = CASE
        WHEN numero_liquidacion IS NOT NULL
        THEN CONCAT('LIQ_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|liq|', numero_liquidacion), 256), 1, 12))
        ELSE NULL
    END,
    archivo_adjunto_hash = CASE
        WHEN archivo_adjunto_hash IS NOT NULL
        THEN SHA2(CONCAT(@anon_salt, '|adh|', archivo_adjunto_hash), 256)
        ELSE NULL
    END;

-- 7. Auditoría: IPs, user-agents y correos/usuarios
UPDATE audit_logs
SET
    actor_email = CASE
        WHEN actor_email IS NOT NULL
        THEN CONCAT('user_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|', actor_email), 256), 1, 16), '@staging.invalid')
        ELSE NULL
    END,
    actor_ip = CASE
        WHEN actor_ip IS NOT NULL
        THEN CONCAT(
            '10.',
            MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|ip|', actor_ip), 256), 1, 4), 16, 10), 254) + 1,
            '.',
            MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|ip|', actor_ip), 256), 5, 4), 16, 10), 254) + 1,
            '.1'
        )
        ELSE NULL
    END,
    actor_user_agent = CASE WHEN actor_user_agent IS NOT NULL THEN 'staging-anon' ELSE NULL END;

UPDATE auditoria_cambio_contrasena
SET
    ip = CASE
        WHEN ip IS NOT NULL
        THEN CONCAT(
            '10.',
            MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|ip|', ip), 256), 1, 4), 16, 10), 254) + 1,
            '.',
            MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|ip|', ip), 256), 5, 4), 16, 10), 254) + 1,
            '.1'
        )
        ELSE NULL
    END,
    user_agent = CASE WHEN user_agent IS NOT NULL THEN 'staging-anon' ELSE NULL END;

UPDATE auditoria_cambios_ti
SET
    usuario = CASE
        WHEN usuario IS NOT NULL
        THEN CONCAT('user_', SUBSTRING(SHA2(CONCAT(@anon_salt, '|', usuario), 256), 1, 16), '@staging.invalid')
        ELSE NULL
    END;

UPDATE audit_asistente_consentimiento
SET
    ip_address = CASE
        WHEN ip_address IS NOT NULL
        THEN CONCAT(
            '10.',
            MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|ip|', ip_address), 256), 1, 4), 16, 10), 254) + 1,
            '.',
            MOD(CONV(SUBSTRING(SHA2(CONCAT(@anon_salt, '|ip|', ip_address), 256), 5, 4), 16, 10), 254) + 1,
            '.1'
        )
        ELSE NULL
    END,
    user_agent = CASE WHEN user_agent IS NOT NULL THEN 'staging-anon' ELSE NULL END;
