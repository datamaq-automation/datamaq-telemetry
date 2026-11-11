"""tests/conftest.py — Configuración global de entorno para ejecución de suites de pruebas."""

import os

# Asegura que DEFAULT_USER_PASSWORD y APP_ENV estén disponibles para tests que inicializan Settings sin env específico
os.environ.setdefault("DEFAULT_USER_PASSWORD", "test-default-user-password-seguro")
os.environ.setdefault("APP_ENV", "test")
