#!/usr/bin/env bash
# tests/scripts/test_deploy_permisos_usuarios.sh
# Valida la prevención de incidentes de permisos (umask 077 vs usuario de servicio, Issue #25).
set -Eeuo pipefail

# Aislamiento de git (#413): dentro de un hook (pre-push), git exporta GIT_DIR y compañía. En un worktree esa
# ruta es absoluta y, sin esto, cada `git` de abajo operaría sobre el repo real: commits, reset --hard y config.
for variable in $(compgen -e | grep '^GIT_' || true); do
    unset "$variable"
done

TEMP_DIR=$(mktemp -d /tmp/datamaq-test-perms-XXXXXX)
trap 'rm -rf "$TEMP_DIR"' EXIT
# Que git no suba más allá del directorio temporal buscando un repo.
GIT_CEILING_DIRECTORIES="$(dirname "$TEMP_DIR")"
export GIT_CEILING_DIRECTORIES

# Todo git va contra el repo temporal, con la identidad de prueba por comando: nunca se escribe en una config.
git() {
    command git -C "$TEMP_DIR" -c user.name="Test Deploy" -c user.email="deploy-test@datamaq.local" "$@"
}

echo "==> [Test Deploy Permisos] Preparando entorno de prueba en $TEMP_DIR..."
cd "$TEMP_DIR"

git init -b main >/dev/null 2>&1

# Commit 1: Estado anterior (v1)
mkdir -p src/test_pkg
echo 'def version(): return "1.0"' > src/test_pkg/__init__.py
chmod 644 src/test_pkg/__init__.py
git add src/
git commit -m "feat: version 1.0" >/dev/null 2>&1
PREVIOUS_COMMIT=$(git rev-parse HEAD)

# Archivo sensible .env que NUNCA debe ser expuesto por la normalización
echo "SECRET_KEY=super_secret_production_key" > .env
chmod 640 .env

# Commit 2: Nueva versión (v2)
echo 'def version(): return "2.0"' > src/test_pkg/__init__.py
echo 'print("Servidor listo")' > src/server.py
git add src/
git commit -m "feat: version 2.0" >/dev/null 2>&1
NEW_COMMIT=$(git rev-parse HEAD)

# Función de ancestros trackeados (idéntica a deploy-server.sh)
ancestros_trackeados() {
    git ls-files | awk -F/ 'NF > 1 { p = ""; for (i = 1; i < NF; i++) { p = (p == "" ? $i : p "/" $i); print p } }'
}

normalizar_permisos() {
    git ls-files -z | xargs -0 -r chmod o+r -- || true
    { echo .; ancestros_trackeados; } | sort -u | xargs -r -d '\n' chmod o+rx -- || true
}

sin_lectura() {
    local ruta
    while IFS= read -r -d '' ruta; do find "$ruta" -maxdepth 0 ! -perm -o=r -print || true; done < <(git ls-files -z)
    while IFS= read -r ruta; do find "$ruta" -maxdepth 0 ! -perm -o=rx -print || true; done < <({ echo .; ancestros_trackeados; } | sort -u)
    return 0
}

echo "==> [Test 1] Verificando detección de archivos restringidos (simulación umask 077)..."
# Simular umask 077 que quita permisos a others
chmod 600 src/server.py
chmod 700 src/test_pkg

SIN_LECTURA_TEST=$(sin_lectura)
if [ -z "$SIN_LECTURA_TEST" ]; then
    echo "ERROR: sin_lectura no detectó los archivos con permisos restrictivos 0600/0700."
    exit 1
fi
echo "✓ Correcto: se detectaron archivos/directorios sin lectura para otros usuarios."

echo "==> [Test 2] Aplicando normalización de permisos (umask 022 + chmod o+r / o+rx)..."
normalizar_permisos

SIN_LECTURA_POST=$(sin_lectura)
if [ -n "$SIN_LECTURA_POST" ]; then
    echo "ERROR: tras normalizar_permisos aún quedan archivos sin lectura: $SIN_LECTURA_POST"
    exit 1
fi
echo "✓ Correcto: todos los archivos y directorios trackeados quedaron legibles."

echo "==> [Test 3] Verificando que .env NO fue expuesto a otros usuarios..."
ENV_PERMS=$(stat -c "%a" .env)
if [ "$ENV_PERMS" != "640" ] && [ "$ENV_PERMS" != "600" ]; then
    echo "ERROR: .env fue modificado indebidamente a permisos $ENV_PERMS (debe ser 640 o 600)."
    exit 1
fi
# Comprobar que no tiene bit o+r
if [ $(( 0$(stat -c "%a" .env) & 0004 )) -ne 0 ]; then
    echo "ERROR: .env tiene permiso de lectura para otros usuarios (bit o+r activo)."
    exit 1
fi
echo "✓ Correcto: .env conservó modo restringido ($ENV_PERMS) sin exponer credenciales."

echo "==> [Test 4] Verificando rollback de código..."
# Simular rollback
git reset --hard "$PREVIOUS_COMMIT" >/dev/null 2>&1
CURRENT_COMMIT=$(git rev-parse HEAD)
if [ "$CURRENT_COMMIT" != "$PREVIOUS_COMMIT" ]; then
    echo "ERROR: rollback falló al restaurar el commit previo."
    exit 1
fi
# Normalizar tras rollback para asegurar que v1 quede legible
normalizar_permisos
SIN_LECTURA_ROLLBACK=$(sin_lectura)
if [ -n "$SIN_LECTURA_ROLLBACK" ]; then
    echo "ERROR: tras rollback y normalización quedan archivos sin lectura: $SIN_LECTURA_ROLLBACK"
    exit 1
fi
echo "✓ Correcto: rollback restauró $PREVIOUS_COMMIT con permisos legibles."

echo "==> [PASS] Todos los escenarios de validación de permisos (#25) superados exitosamente."
