-- scripts/sql/verificar_anonimizacion_staging.sql
-- Devuelve el total de filas que violan la política de anonimización (#407).
-- Un resultado > 0 debe abortar el refresco antes de reemplazar la base de staging.

SELECT
    (SELECT COUNT(*) FROM users
     WHERE username NOT LIKE 'user!_%@staging.invalid' ESCAPE '!'
        OR password_hash NOT LIKE '$anon$%'
        OR totp_secret IS NOT NULL
        OR totp_enabled != 0
        OR totp_backup_codes IS NOT NULL)
  + (SELECT COUNT(*) FROM dispositivos_confiables
     WHERE revocado != 1 OR user_agent != 'staging-anon')
  + (SELECT COUNT(*) FROM tokens_acceso_personal
     WHERE revocado_en IS NULL OR prefijo NOT LIKE 'dmk!_anon!_%' ESCAPE '!')
  + (SELECT COUNT(*) FROM oauth_clients
     WHERE client_id NOT LIKE 'anon!_cli!_%' ESCAPE '!'
        OR redirect_uris != 'https://staging.invalid/oauth/callback')
  + (SELECT COUNT(*) FROM oauth_codes WHERE used != 1)
  + (SELECT COUNT(*) FROM oauth_refresh_tokens WHERE revoked_at IS NULL)
  + (SELECT COUNT(*) FROM organizations
     WHERE (nombre IS NOT NULL AND nombre NOT LIKE 'Org!_%' ESCAPE '!')
        OR (email_contacto IS NOT NULL AND email_contacto NOT LIKE 'contacto!_%@staging.invalid' ESCAPE '!'))
  + (SELECT COUNT(*) FROM facilities
     WHERE name NOT LIKE 'Planta!_%' ESCAPE '!'
        OR (address IS NOT NULL AND address NOT LIKE 'Direccion!_%' ESCAPE '!'))
  + (SELECT COUNT(*) FROM tarifa_capacidad WHERE fuente_archivo NOT LIKE 'anon/%.pdf')
  + (SELECT COUNT(*) FROM factura_verificada WHERE fuente_archivo NOT LIKE 'anon/%.pdf')
  + (SELECT COUNT(*) FROM parametro_regulatorio WHERE fuente_archivo NOT LIKE 'anon/%.pdf')
  + (SELECT COUNT(*) FROM audit_logs
     WHERE (actor_email IS NOT NULL AND actor_email NOT LIKE 'user!_%@staging.invalid' ESCAPE '!')
        OR (actor_user_agent IS NOT NULL AND actor_user_agent != 'staging-anon')
        OR (actor_ip IS NOT NULL AND actor_ip NOT LIKE '10.%'))
  AS violaciones_anonimizacion;
