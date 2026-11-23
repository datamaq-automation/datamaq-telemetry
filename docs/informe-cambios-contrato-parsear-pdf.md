# Informe de Cambios de Contrato — Extracción de facturas PDF: origen y confianza del OCR

> **Para:** equipo de `app-datamaq`
> **Fecha:** 2026-11-23 · Issue #197 (fallback OCR para facturas escaneadas), Step 6.3
> **Estado:** implementado en la rama `feat/issue-197-ocr-integracion-facturas`, **todavía no desplegado**.
> **Tipo de cambio:** **aditivo, sin breaking changes** según `CONVENTIONS.md` §5: se agregan dos campos
> opcionales a `FacturaParseadaDTO`. No se quita, renombra ni cambia el tipo de ningún campo existente.

---

## 1. Resumen

`POST /api/v1/facturas/parsear-pdf` ahora informa **cómo se obtuvo el texto** del que salen los valores de la
factura y, cuando fue OCR, **la confianza media que reporta el motor (Tesseract)**:

| Campo (camelCase) | Tipo | Valores |
|---|---|---|
| `metodoExtraccion` | `"texto_nativo" \| "ocr" \| null` | `texto_nativo`: el PDF tenía capa de texto suficiente. `ocr`: no alcanzó y se reconoció la imagen. |
| `confianzaMediaOcr` | `number \| null` | De 0 a 100. Solo con `metodoExtraccion = "ocr"`; `null` con `texto_nativo`. |

Los dos campos son opcionales: un cliente que no los conoce sigue funcionando sin cambios.

---

## 2. Qué significa cada campo

### `metodoExtraccion`

- `texto_nativo`: el texto sale de la capa de texto del PDF (`pdfplumber`). **No** se ejecutó OCR.
- `ocr`: el texto nativo era vacío o tenía menos de 50 caracteres (criterio sin cambios) y se recurrió al OCR.
- `null`: solo aparece si un cliente arma un `FacturaParseadaDTO` a mano (por ejemplo, el cuerpo de
  `/generar-informe`). `/parsear-pdf` siempre informa uno de los dos valores.
- Los valores **no** son `pdf_nativo` ni `ocr_asistido`: esos términos pertenecen al histórico de facturas
  (`metodo_ingesta`) y describen otra cosa.
- Describe el **origen del texto**. No mide la exactitud de los datos extraídos.

### `confianzaMediaOcr`

- Es el **promedio, por palabra y entre todas las páginas, de la confianza que Tesseract informa** para cada palabra
  que reconoció (escala 0 a 100 del propio motor).
- **Es una estimación del motor OCR. NO es la probabilidad de que la factura, ni ninguno de sus campos, haya sido
  interpretada correctamente.** No debe mostrarse como "porcentaje de acierto".
- `null` cuando `metodoExtraccion` es `texto_nativo`: el texto nativo no pasa por un reconocimiento y no hay una
  confianza que informar. No se reemplaza por 100.
- Con OCR, el valor es siempre **≥ 60**: el umbral actual (sin cambios) rechaza con `422` los textos cuya confianza
  media es menor. Por eso el campo no distingue por debajo de ese valor.
- Es un promedio de toda la página: un dígito mal leído entre cientos de palabras casi no lo mueve. Una confianza
  alta no garantiza datos correctos, y una confianza baja no implica que estén mal.
- Este paso **no** informa confianza por campo, ni clasificaciones (alta, media o baja), ni un puntaje combinado.

---

## 3. Ejemplos (ilustrativos; se muestran solo algunos campos)

Texto nativo:

```json
{ "distribuidora": "EDELAP", "periodo": "2024-11", "totalAPagarArs": 21031736.78,
  "metodoExtraccion": "texto_nativo", "confianzaMediaOcr": null }
```

OCR:

```json
{ "distribuidora": "EDELAP", "periodo": "2024-11", "totalAPagarArs": 21031736.78,
  "metodoExtraccion": "ocr", "confianzaMediaOcr": 87.5 }
```

---

## 4. Impacto en los endpoints

| Endpoint | Impacto |
|---|---|
| `POST /api/v1/facturas/parsear-pdf` | La respuesta suma `metodoExtraccion` y `confianzaMediaOcr` (siempre presentes; la segunda puede ser `null`). Los demás campos y los códigos de error (`415`, `400`, `413`, `422`, `503`, `504`) no cambian. |
| `POST /api/v1/facturas/generar-informe` | **Sin cambio funcional.** Recibe el mismo DTO como cuerpo, así que acepta los dos campos pero **los ignora**: el informe es idéntico con o sin ellos. Enviar la respuesta de `/parsear-pdf` tal cual funciona. |

Detalles:

- Un cuerpo de `/generar-informe` **sin** los campos nuevos (cualquier cliente anterior) sigue siendo válido.
- Si se envían, se validan: `metodoExtraccion` solo admite `texto_nativo` u `ocr` (o `null`), y `confianzaMediaOcr`
  debe estar entre 0 y 100. Un valor fuera de esos conjuntos responde `422`, como cualquier otro campo inválido.
- El esquema OpenAPI de `FacturaParseadaDTO` suma los dos campos como **no obligatorios**, con su descripción.

---

## 5. Qué revisar en `app-datamaq`

- **Zod:** declararlos como `z.enum(["texto_nativo", "ocr"]).nullable().optional()` y
  `z.number().min(0).max(100).nullable().optional()` (o `.nullable().default(null)`), para no romper contra un backend
  anterior al despliegue. Usar `safeParse` tolerante (`CONVENTIONS.md` §5).
- **Cómo mostrarlo:** presentar `metodoExtraccion` como el origen del texto (por ejemplo, "Extraída por OCR"). Si se
  muestra `confianzaMediaOcr`, rotularla como "confianza del OCR" y no como "exactitud" ni "porcentaje de acierto".
- **Cuándo ocultarlo:** con `texto_nativo` la confianza es `null`: no mostrar ningún valor.

---

## 6. Qué no cambia

- Ningún campo existente del DTO (nombres, tipos, nulabilidad) ni los alias camelCase.
- Los valores extraídos: son los mismos sea cual sea el origen del texto.
- El criterio de 50 caracteres para recurrir al OCR y el umbral de confianza de 60 del OCR.
- Los errores y sus códigos HTTP.
- Las advertencias internas de coherencia (Step 6.2): siguen siendo solo de log y no forman parte de la respuesta.

---

## 7. Limitaciones conocidas

- La confianza no está calibrada contra facturas reales: es un dato del motor, no una medida de acierto.
- El origen se decide solo por la cantidad de caracteres del texto nativo. Un PDF mixto (páginas escaneadas y
  nativas) o un escaneo con una capa de texto defectuosa se informa como `texto_nativo` si esa capa alcanza los 50
  caracteres.
- Un OCR exitoso no implica una extracción exitosa: el texto reconocido puede no coincidir con lo que esperan los
  regex del extractor, y en ese caso la respuesta es `422`.
