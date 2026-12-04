#!/usr/bin/env bash
# scripts/setup_ci_mysql.sh — Aprovisionamiento idempotente de la base datamaq_ci y usuario ci_test (#399 / CI-6).
#
# Control ISO/IEC 27001:2022 A.8.31 (separación de entornos de desarrollo, prueba y producción)
# y Decisión 2026-11-27 (D6: base datamaq_ci aislada en 127.0.0.1:3306 para el runner autoalojado).
#
# Criterios de aceptación (#399):
# 1. Base datamaq_ci y usuario ci_test con permisos solo sobre datamaq_ci.
# 2. Sin acceso a la base de desarrollo (verificado con SHOW GRANTS).
# 3. Credenciales en archivo protegido (modo 600) propiedad del runner.

set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Defaults
DB_NAME="datamaq_ci"
DB_USER="ci_test"
DB_HOST="127.0.0.1"
DB_PORT="3306"
FORCE_PASSWORD=""
DRY_RUN=false

# Detectar usuario de runner o fallback a usuario actual
if id "gh-runner" &>/dev/null; then
    RUNNER_USER="gh-runner"
    DEFAULT_DEST_FILE="/home/gh-runner/.env.test"
else
    RUNNER_USER="$(id -un)"
    DEFAULT_DEST_FILE="${HOME}/.env.test"
fi
DEST_FILE="${DEFAULT_DEST_FILE}"

mostrar_ayuda() {
    cat <<EOF
Uso: sudo $0 [opciones]

Aprovisiona la base de datos MySQL 'datamaq_ci' y el usuario 'ci_test' para el runner autoalojado (#399).

Opciones:
  --db-name <nombre>       Nombre de la base de test (default: $DB_NAME)
  --db-user <usuario>      Usuario de MySQL de test (default: $DB_USER)
  --db-host <host>         Host de MySQL (default: $DB_HOST)
  --db-port <puerto>       Puerto de MySQL (default: $DB_PORT)
  --dest-file <ruta>       Ruta de guardado de credenciales (default: $DEFAULT_DEST_FILE)
  --runner-user <usuario>  Usuario Linux propietario del archivo (default: $RUNNER_USER)
  --force-password <pass>  Contraseña fija (opcional; si se omite, se genera aleatoria segura)
  --dry-run                Muestra las sentencias y acciones sin ejecutarlas
  --help                   Muestra esta ayuda
EOF
}

# Parseo de argumentos
while [[ $# -gt 0 ]]; do
    case "$1" in
        --db-name)
            DB_NAME="$2"
            shift 2
            ;;
        --db-user)
            DB_USER="$2"
            shift 2
            ;;
        --db-host)
            DB_HOST="$2"
            shift 2
            ;;
        --db-port)
            DB_PORT="$2"
            shift 2
            ;;
        --dest-file)
            DEST_FILE="$2"
            shift 2
            ;;
        --runner-user)
            RUNNER_USER="$2"
            shift 2
            ;;
        --force-password)
            FORCE_PASSWORD="$2"
            shift 2
            ;;
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        --help|-h)
            mostrar_ayuda
            exit 0
            ;;
        *)
            echo "Error: Argumento no reconocido: $1" >&2
            mostrar_ayuda
            exit 2
            ;;
    esac
done

# La base va dentro del SQL de permisos: otro valor daría acceso a datos que no son de test.
if [[ "$DB_NAME" != "datamaq_ci" ]]; then
    echo "Error: solo se aprovisiona la base 'datamaq_ci' (recibido: '$DB_NAME')." >&2
    exit 2
fi

echo "==> Aprovisionamiento de base MySQL de test para CI (#399)"
echo "  Base de datos:  $DB_NAME"
echo "  Usuario MySQL:  $DB_USER"
echo "  Destino creds:  $DEST_FILE (usuario: $RUNNER_USER)"

# Generar o usar contraseña
if [[ -n "$FORCE_PASSWORD" ]]; then
    PASSWORD="$FORCE_PASSWORD"
else
    PASSWORD="$(openssl rand -hex 24)"
fi

# Sentencias SQL para aprovisionamiento con privilegios acotados
SQL_SCRIPT="
CREATE DATABASE IF NOT EXISTS \`${DB_NAME}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '${DB_USER}'@'localhost' IDENTIFIED BY '${PASSWORD}';
ALTER USER '${DB_USER}'@'localhost' IDENTIFIED BY '${PASSWORD}';
REVOKE ALL PRIVILEGES, GRANT OPTION FROM '${DB_USER}'@'localhost';
GRANT ALL PRIVILEGES ON \`${DB_NAME}\`.* TO '${DB_USER}'@'localhost';
FLUSH PRIVILEGES;
"

if [[ "$DRY_RUN" = true ]]; then
    echo "[DRY-RUN] Sentencias SQL a ejecutar:"
    echo "${SQL_SCRIPT//$PASSWORD/<PASSWORD>}"
    echo "[DRY-RUN] Archivo a generar en: $DEST_FILE"
    echo "MYSQL_TEST_URL=\"mysql+pymysql://${DB_USER}:<PASSWORD>@${DB_HOST}:${DB_PORT}/${DB_NAME}?charset=utf8mb4\""
    echo "✓ [DRY-RUN] Simulación finalizada exitosamente."
    exit 0
fi

# Ejecutar sentencias en MySQL (intentando auth_socket local o root)
echo "→ Aplicando sentencias SQL en MySQL local..."
# Por stdin: en los argumentos, la contraseña quedaría a la vista en la lista de procesos.
if mysql -u root <<<"$SQL_SCRIPT" 2>/dev/null; then
    echo "✓ Sentencias SQL aplicadas vía root."
elif sudo mysql <<<"$SQL_SCRIPT" 2>/dev/null; then
    echo "✓ Sentencias SQL aplicadas vía sudo mysql."
else
    echo "Error: No fue posible conectarse a MySQL como administrador para crear la base y usuario." >&2
    echo "Verifique que el servicio mysql esté activo y que cuente con privilegios de administrador." >&2
    exit 1
fi

# Validar criterio de aceptación 1: SHOW GRANTS
echo "→ Validando permisos asignados a '${DB_USER}'@'localhost'..."
GRANTS_OUTPUT="$(mysql -u root -e "SHOW GRANTS FOR '${DB_USER}'@'localhost';" 2>/dev/null || sudo mysql -e "SHOW GRANTS FOR '${DB_USER}'@'localhost';" 2>/dev/null || true)"

if echo "$GRANTS_OUTPUT" | grep -q "ALL PRIVILEGES ON \`${DB_NAME}\`.\*"; then
    echo "✓ Permisos sobre '$DB_NAME' otorgados correctamente."
else
    echo "Error: '${DB_USER}' no tiene los permisos esperados sobre '$DB_NAME'." >&2
    echo "$GRANTS_OUTPUT" >&2
    exit 1
fi

if echo "$GRANTS_OUTPUT" | grep -qi "datamaq_telemetry"; then
    echo "ERROR DE SEGURIDAD: '${DB_USER}' tiene acceso a la base de desarrollo 'datamaq_telemetry'." >&2
    exit 1
fi
echo "✓ Validación de seguridad superada: sin acceso a la base de desarrollo."

# Escribir archivo de credenciales en modo 600
echo "→ Escribiendo credenciales en $DEST_FILE..."
mkdir -p "$(dirname "$DEST_FILE")"
# Nace con modo 600 (install reemplaza el destino, también si era un enlace).
install -m 600 /dev/null "$DEST_FILE"
cat <<EOF > "$DEST_FILE"
# Credenciales de test MySQL generadas por scripts/setup_ci_mysql.sh (#399)
# Generado: $(date -u +"%Y-%m-%d %H:%M:%SZ")
# ISO/IEC 27001 A.8.31: entorno de pruebas aislado
MYSQL_TEST_URL="mysql+pymysql://${DB_USER}:${PASSWORD}@${DB_HOST}:${DB_PORT}/${DB_NAME}?charset=utf8mb4"
TEST_MYSQL_URL="mysql+pymysql://${DB_USER}:${PASSWORD}@${DB_HOST}:${DB_PORT}/${DB_NAME}?charset=utf8mb4"
EOF

chmod 600 "$DEST_FILE"
if id "$RUNNER_USER" &>/dev/null && [[ "$(id -u)" -eq 0 ]]; then
    chown "$RUNNER_USER:$RUNNER_USER" "$DEST_FILE"
fi

echo "✓ Archivo $DEST_FILE configurado con permisos 600."
echo "==> Aprovisionamiento de CI MySQL completado con éxito."
