# Facturas de la distribuidora y costo estimado

Quién puede ver estos datos: [`roles-y-permisos.md`](roles-y-permisos.md). Lectura de PDF escaneados:
[`ocr-fallback-facturas.md`](ocr-fallback-facturas.md).

## Qué representa cada documento

Las facturas se cargan por **planta y período**, no por medidor. Una planta puede recibir dos documentos del mismo mes:

| `tipoDato` | Proveedor | Qué trae |
|---|---|---|
| `potencia` | EDELAP | Potencia contratada, demanda registrada, excesos, y la energía que midió la distribuidora |
| `energia` | CAMMESA | Energía facturada y los cargos del mercado mayorista (potencia, adicionales, transporte, otros) |

`null` significa «sin dato», nunca cero.

- **Demanda registrada** (`potenciaAdquirida*Kw`): lo que midió el medidor, no la contratada más el exceso. Fuera de
  punta es el mayor entre resto y valle, como en la factura.
- **Energía registrada** (`energiaRegistrada*Kwh`, `energiaReactiva*Kvarh`): viene en el documento de potencia. No es
  energía facturada: se muestra con su propio nombre y no se suma con `energiaFacturadaKwh`. Se mide en media tensión,
  así que incluye las pérdidas del transformador.
- **Importes:** `importe_neto_ars + importe_impuestos_ars = importe_total_ars`.

## Lectura del PDF

`src/infrastructure/pdfplumber/parser_factura_distribuidora.py`. Si no encuentra el total, o si las franjas de energía no
suman el total impreso, falla con `FacturaDistribuidoraIlegibleError`: no completa con ceros. Hay parsers para EDELAP y
CAMMESA. Antes de dar por bueno uno nuevo hacen falta al menos dos facturas reales de esa distribuidora.

## Costo estimado del mes en curso

`GET /api/v1/sge/plantas/{planta_id}/costo-estimado` (`consultar_costo_estimado.py`). El mes es el calendario, en hora
argentina.

- **Energía** = kWh medidos en el mes × $/kWh de la última factura de energía. Usa la tarifa integral de CAMMESA si
  existe y, si no, el promedio. Falta un dato: `null`, nunca un número parcial.
- **Potencia** = contratada + excesos, con la tarifa de la última factura de potencia. La demanda del mes es el mayor
  promedio de 15 minutos de reloj (:00, :15, :30, :45), separado en punta (18 a 23 h) y fuera de punta. Si la acometida
  declara distribuidora o esquema de potencia, se usa la estrategia de esa tarifa (`calculo_potencia_estrategias.py`):
  EDELAP y Edesur no se calculan igual. Falta un dato: `null` con `motivoPotenciaSinDato`.
- `avisoTarifaDesactualizada` es `true` si pasaron más de 35 días desde el cierre del período de la factura usada.

## Tarifas y parámetros regulatorios

Viven en SQL con vigencia, distribuidora, tarifa y fuente (`models_parametros_regulatorios.py`), no como constantes en
el código. Una corrección es una fila nueva, no un cambio de la anterior. Si falta un parámetro no se inventa: el período
sale sin cifra. Se cargan con `scripts/cargar_tarifa.py`.
