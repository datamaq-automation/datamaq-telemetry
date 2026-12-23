# Registros del SGC: guía de uso de la API

Para crear, completar y liberar los registros de puesta en marcha FR-15 (Automate) y FR-17 (SmartPlus).
Diseño y decisiones: `specs/registros-sgc.md`.

**Acceso:** solo superadmin con su sesión. Un operador, un cliente OAuth o un PAT reciben 403.

## Rutas

Todas empiezan con `/api/v1/sgc/registros`.

| Método y ruta | Para qué |
|---|---|
| `GET /plantillas/{tipo}` | Ver los campos, su tipo y qué se exige para liberar |
| `POST /` (sin la barra final) | Crear un borrador, completo o no |
| `GET /` (sin la barra final) | Listar. Filtros: `tipo`, `estado`, `planta_id`, `dispositivo_id`, `limite`, `offset` |
| `GET /{id}` | Ver un registro |
| `PATCH /{id}` | Cambiar campos de un borrador; `null` borra el campo |
| `POST /{id}/liberar` | Cerrar como LIBERADO |
| `POST /{id}/no-liberar` | Cerrar como NO_LIBERADO, con motivo |
| `POST /{id}/reemplazos` | Corregir un registro cerrado con un borrador nuevo |

## Ejemplo

```bash
API=https://api.example/api/v1/sgc/registros
AUTH="Authorization: Bearer $TOKEN"

# 1. Crear el borrador
curl -X POST "$API" -H "$AUTH" -H 'Content-Type: application/json' -d '{
  "tipo": "FR-15", "planta_id": "planta-ejemplo", "dispositivo_id": "dispositivo-ejemplo",
  "datos": {"trabajo": "Puesta en marcha", "fecha_trabajo": "2026-12-22"}
}'

# 2. Completar por partes, en planta
curl -X PATCH "$API/$ID" -H "$AUTH" -H 'Content-Type: application/json' -d '{
  "datos": {
    "conteo_inicio": "2026-12-22T10:00:00-03:00", "conteo_fin": "2026-12-22T11:00:00-03:00",
    "conteo_a": 500, "conteo_b": 503,
    "fotos_url": "https://drive.google.com/drive/folders/ejemplo"
  }
}'

# 3. Liberar
curl -X POST "$API/$ID/liberar" -H "$AUTH"
```

Si falta algo, la respuesta es 422 con la lista completa y el registro sigue en borrador:

```json
{"detail": {"codigo": "registro_incompleto", "mensaje": "El registro no cumple lo que exige la plantilla para liberar.",
  "problemas": [{"campo": "hora_correcta", "etiqueta": "Hora correcta", "motivo": "falta completar"}]}}
```

## Reglas

- **FR-15:** el conteo independiente (A) tiene que ser de 500 unidades o más, y |B - A| / A de 1 % o menos.
- **Un registro cerrado no se edita ni se borra** (409). Para corregirlo, o para cargar una recepción que llegó después,
  se crea un reemplazo: copia los datos y vuelve a pasar por la liberación.
- **`recepcion_pendiente`** pasa a `false` con puesto, nombre y fecha de quien recibió, o con la fecha de su respuesta al
  correo.
- **`integridad_verificada: false`** significa que el contenido guardado no coincide con la huella del cierre: alguien lo
  cambió por fuera de la API.
- **Nunca anotar claves.** Del diagrama van solo el lugar del respaldo y su huella SHA-256.
- Las fechas van como `AAAA-MM-DD`; las fechas con hora llevan zona horaria.
