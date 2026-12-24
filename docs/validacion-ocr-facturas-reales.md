# Validación del fallback OCR con facturas EDELAP reales

El fallback OCR de `POST /api/v1/facturas/parsear-pdf` (`OCR_FALLBACK_HABILITADO`) viene **apagado**. Los tests del
repositorio usan imágenes sintéticas y texto simulado: demuestran el recorrido y el manejo de errores, **no** que el OCR
lea una factura real de EDELAP. Antes de encender el flag en cualquier entorno hay que correr esta prueba.

Si el criterio de aceptación no se cumple, el fallback **permanece apagado**.

## Reglas de seguridad

- **Las facturas no se suben, no se versionan y no se copian dentro del repositorio.** Viven en una carpeta privada
  fuera de cualquier clon (por ejemplo `~/tmp/ocr-prueba-privada/`, con permisos `700`; el PDF, `600`) y se borran al
  terminar.
- El archivo con los valores correctos (la referencia) también es privado y está fuera del repositorio.
- El script **nunca imprime valores**: solo `OK` / `FALLA` / `NO_EXTRAIDO` por campo, más métricas del OCR.
- En el informe y en la descripción del PR las facturas se nombran `F1`, `F2`, `F3`: sin nombres de cliente, números de
  factura, importes, domicilios ni fechas.

## Qué se necesita

- 3 facturas EDELAP **escaneadas** (PDF sin capa de texto) de buena calidad: unos 200–300 DPI, derechas y sin recortes.
  Una captura de pantalla o una foto de baja resolución **no sirve**: el experimento previo con una captura de 562 × 601
  px no extrajo ningún dato exacto.
- Si el PDF tiene páginas ajenas a la factura (el OCR admite hasta 5 páginas), indicar cuáles son las de EDELAP.
- Un entorno Linux con Tesseract y el idioma español: `tesseract --list-langs` debe listar `spa` (ver README).
- El entorno del proyecto (`.venv` con `requirements.lock`) y `APP_ENV=test`.

## Archivo de referencia (privado)

Un JSON por factura, con los valores correctos leídos a mano de la factura impresa, usando los nombres de campo del
extractor. Los importes en pesos y las magnitudes van como números (por ejemplo `20877663.46`), el período como
`AAAA-MM`:

```json
{
  "distribuidora": "EDELAP",
  "periodo": "AAAA-MM",
  "numero_factura": "...",
  "tarifa": "...",
  "dias_facturados": 30,
  "potencia_contratada_punta_kw": 0.0,
  "potencia_contratada_fuera_punta_kw": 0.0,
  "potencia_registrada_punta_kw": 0.0,
  "potencia_registrada_fuera_punta_kw": 0.0,
  "energia_registrada_activa_kwh": 0.0,
  "energia_registrada_reactiva_punta_kvarh": 0.0,
  "energia_registrada_reactiva_resto_kvarh": 0.0,
  "energia_registrada_reactiva_valle_kvarh": 0.0,
  "total_a_pagar_ars": 0.0
}
```

La fecha de vencimiento **no** se extrae hoy: no figura entre los campos.

## Procedimiento

Desde la raíz del repositorio, con el entorno activado. `FACTURA_PDF` y `REFERENCIA` son rutas privadas;
`PAGINAS` (opcional) lista las páginas de EDELAP, contadas desde 1 (`PAGINAS=3` o `PAGINAS=1,2`):

```bash
FACTURA_PDF=~/tmp/ocr-prueba-privada/f1.pdf REFERENCIA=~/tmp/ocr-prueba-privada/f1.json PAGINAS=3 \
APP_ENV=test PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python - <<'PY'
import io, json, os, time

import pypdfium2 as pdfium

from src.infrastructure.ocr.texto_pdf_escaneado import extraer_texto_pdf_escaneado
from src.infrastructure.pdfplumber.extractor_factura_en_memoria import ExtractorFacturaEnMemoria

CAMPOS = [  # (campo, obligatorio)
    ("distribuidora", True), ("periodo", True),
    ("potencia_contratada_punta_kw", True), ("potencia_contratada_fuera_punta_kw", True),
    ("potencia_registrada_punta_kw", True), ("potencia_registrada_fuera_punta_kw", True),
    ("energia_registrada_activa_kwh", True), ("energia_registrada_reactiva_punta_kvarh", True),
    ("energia_registrada_reactiva_resto_kvarh", True), ("energia_registrada_reactiva_valle_kvarh", True),
    ("total_a_pagar_ars", True),
    ("numero_factura", False), ("tarifa", False), ("dias_facturados", False),
]

documento = pdfium.PdfDocument(os.path.expanduser(os.environ["FACTURA_PDF"]))
paginas = [int(p) - 1 for p in os.environ.get("PAGINAS", "").split(",") if p] or list(range(len(documento)))
seleccion = pdfium.PdfDocument.new()
seleccion.import_pages(documento, paginas)
contenido = io.BytesIO()
seleccion.save(contenido)  # en memoria: no se escribe ningún PDF a disco
referencia = json.load(open(os.path.expanduser(os.environ["REFERENCIA"]), encoding="utf-8"))

inicio = time.monotonic()
try:
    factura = ExtractorFacturaEnMemoria(extraer_texto_pdf_escaneado).extraer(contenido.getvalue())
except Exception as e:  # el mensaje de estos errores no incluye valores de la factura
    print(f"EXTRACCION FALLIDA: {type(e).__name__}: {e}")
    raise SystemExit(1)
print(f"extraccion terminada en {time.monotonic() - inicio:.1f} s")

ok = falla = no_extraido = 0
for campo, obligatorio in CAMPOS:
    obtenido, esperado = getattr(factura, campo), referencia.get(campo)
    if obtenido is None:
        estado = "NO_EXTRAIDO"; no_extraido += 1
    elif obtenido == esperado:
        estado = "OK"; ok += 1
    else:
        estado = "FALLA"; falla += 1
    print(f"{campo:45s} {'obligatorio' if obligatorio else 'opcional':12s} {estado}")
print(f"RESUMEN: ok={ok} falla(valor distinto)={falla} no_extraido={no_extraido}")
PY
```

Si la extracción falla (`EXTRACCION FALLIDA`), la factura cuenta como «no extraída»: no hay valores incorrectos, pero
tampoco datos. Es un 422, 503 o 504 según el tipo de error.

## Criterio de aceptación

Con las 3 facturas:

1. **Cero errores silenciosos:** ningún campo (obligatorio u opcional) con estado `FALLA`. Un valor distinto del real
   que se devuelve como correcto es peor que un 422, porque el cliente lo toma por bueno.
2. **Al menos 2 de las 3 facturas** con **todos los campos obligatorios** en `OK`.

Si no se cumple cualquiera de los dos, el fallback sigue apagado y se documenta qué falló (en términos de campos y
categorías, sin valores).

## Cómo documentar el resultado

Una tabla anónima en la descripción del PR (o en el issue #197), sin valores:

| Factura | Calidad aprox. (DPI) | Páginas | Extracción | Obligatorios OK | Opcionales OK | Campos con FALLA | Tiempo |
|---|---|---|---|---|---|---|---|
| F1 | … | … | … | … | … | … | … |
| F2 | … | … | … | … | … | … | … |
| F3 | … | … | … | … | … | … | … |

(Plantilla: **todavía no hay resultados**. La validación con facturas reales está pendiente.)

## Después de aprobarla

Encender `OCR_FALLBACK_HABILITADO=True` primero en **staging**, con Tesseract y `spa` instalados, y repetir la prueba por el
endpoint. No activarlo en producción sin una decisión expresa del dueño.
