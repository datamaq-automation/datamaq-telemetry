# Fallback OCR de facturas escaneadas

`POST /api/v1/facturas/parsear-pdf` extrae los datos de una factura EDELAP desde el texto del PDF (`pdfplumber`). Un PDF
escaneado no tiene texto, así que sin ayuda se rechaza. El **fallback OCR** reconoce el texto de la imagen con Tesseract y lo
pasa por los mismos regexes. Está **apagado por defecto** y **no se validó con facturas reales** (ver
[`validacion-ocr-facturas-reales.md`](validacion-ocr-facturas-reales.md)): no se debe encender en producción hasta hacerlo.

## Cómo funciona

1. Se extrae el texto nativo del PDF. Si tiene **50 caracteres o más** (sin contar espacios de los bordes), se usa y **no se
   ejecuta OCR**.
2. Si tiene menos, y el fallback está encendido, se ejecuta el OCR: se verifica que Tesseract y el idioma `spa` estén
   instalados, se rasteriza cada página (300 DPI), se limpia (escala de grises, autocontraste y filtro de mediana) y se
   reconoce con Tesseract.
3. El texto reconocido se valida (ver «Límites») y pasa por los mismos regexes de EDELAP.

El endpoint exige usuario autenticado, ejecuta el parseo fuera del event loop (threadpool) y solo reconoce facturas EDELAP.

## Requisitos

- **Tesseract con el idioma español**, solo si se enciende el fallback:
  ```bash
  sudo apt install -y tesseract-ocr tesseract-ocr-spa
  tesseract --list-langs   # debe listar `spa`
  ```
- El idioma (`spa`) y la resolución (300 DPI) no son configurables.
- Con el valor por defecto no hace falta instalar nada.

## Configuración y activación

| Variable | Por defecto | Qué hace |
|---|---|---|
| `OCR_FALLBACK_HABILITADO` | `False` | Conecta el OCR al endpoint. Con `False` el endpoint responde como antes de incorporarlo. |
| `OCR_MAX_CONCURRENTES` | `2` | Máximo de OCR simultáneos **por proceso** (mínimo 1). Al alcanzarlo, el siguiente PDF escaneado se rechaza al instante, sin cola. |

Ambas se leen de `Settings` (variables de entorno o `.env`). Para activarlo: instalar Tesseract y `spa`, poner
`OCR_FALLBACK_HABILITADO=True` y reiniciar el servicio. Se recomienda probarlo antes en staging.

## Comportamiento esperado

| Situación | Respuesta |
|---|---|
| Fallback apagado y PDF sin ningún texto | 422 «El PDF no contiene texto extraíble.» |
| Fallback apagado y PDF con poco texto (no vacío) | Se parsea como antes, sin OCR |
| Fallback encendido y texto nativo suficiente | Sin OCR: se parsea el texto nativo |
| Fallback encendido, PDF escaneado y OCR correcto | 200 con los datos, si el texto cumple el formato de EDELAP |
| Tesseract no instalado o sin el idioma `spa` | 503 `ocr_no_disponible` |
| Ya hay `OCR_MAX_CONCURRENTES` OCR en curso | 503 `ocr_no_disponible`, al instante |
| La verificación de Tesseract o el OCR superan el tiempo máximo | 504 `ocr_tiempo_excedido` |
| PDF corrupto (no se puede abrir) | 422; no se ejecuta OCR |
| Más de 5 páginas, o una página demasiado grande | 422 («El PDF tiene N páginas y el límite para OCR es 5.») |
| Texto reconocido insuficiente o dudoso | 422 con la métrica que falló |
| El texto reconocido no es una factura EDELAP o no tiene los campos esperados | 422 |
| Archivo que no es PDF / vacío / de más de 10 MiB | 415 / 400 / 413 (sin cambios) |

Los 503 y 504 usan siempre esos textos fijos: no incluyen detalles de la instalación. Los 422 devuelven el mensaje del error de
dominio.

## Límites

| Límite | Valor |
|---|---|
| Texto nativo mínimo para no usar OCR | 50 caracteres |
| Páginas por PDF | 5 |
| Resolución de rasterizado | 300 DPI |
| Tamaño de página | hasta 40 megapíxeles |
| Tiempo por página / total del documento | 30 s / 60 s |
| Verificación de Tesseract | 10 s |
| Texto reconocido válido | al menos 100 caracteres, al menos el 50 % letras o dígitos y confianza media de Tesseract de al menos 60 (de 0 a 100) |
| Tamaño del PDF | 10 MiB |

Los umbrales del texto reconocido y de los tiempos son **provisionales**: están pendientes de calibrar con facturas reales.

## Limitaciones conocidas

- **No hay evidencia de que lea facturas reales.** Los regexes de EDELAP están escritos para el texto de `pdfplumber`: un
  escaneo puede seguir dando 422 por campos no encontrados, o devolver un valor con formato válido pero dígitos mal leídos.
- La calidad del escaneo importa. En pruebas internas con la configuración por defecto, una captura de pantalla de baja
  resolución (562 × 601 px) no produjo ninguna palabra.
- Un PDF con texto nativo en alguna página y el resto escaneado se trata como nativo si el conjunto llega a 50 caracteres.
- La respuesta **no indica** si los datos vinieron del texto nativo o del OCR.
- El tope de simultáneos es por proceso, y el parseo con OCR consume CPU y memoria (rasteriza hasta 5 páginas y lanza Tesseract por
  página).
- Solo se reconocen facturas de EDELAP.

## Qué se registra

Los logs no incluyen el contenido de la factura: solo la cantidad de caracteres del texto nativo («Texto nativo insuficiente»),
las métricas del OCR (páginas, palabras, caracteres, confianza y duración) y los rechazos por saturación («OCR rechazado»).

## Ver también

- [`validacion-ocr-facturas-reales.md`](validacion-ocr-facturas-reales.md): cómo probarlo con facturas reales, sin exponer datos, y el
  criterio de aceptación.
- `README.md`, sección de requisitos previos: instalación de Tesseract.
