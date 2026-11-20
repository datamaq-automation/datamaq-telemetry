# SRS — Especificación de Requisitos de Software
## Módulo de procesamiento y análisis de facturas eléctricas

**Proyecto:** DataMaq Telemetry

###  Introducción

**Propósito**

Este documento describe los requisitos funcionales y no funcionales del módulo de procesamiento y análisis de facturas eléctricas desarrollado como parte del proyecto DataMaq Telemetry.

**Alcance**

El módulo permite recibir facturas eléctricas en formato PDF, validar los archivos, extraer información disponible y generar un diagnóstico a partir de los datos obtenidos.

El alcance de esta especificación se limita al módulo de facturas y no comprende el funcionamiento general de la plataforma de telemetría.

**Objetivos**

- Automatizar la extracción de información de facturas eléctricas.
- Organizar los datos obtenidos en estructuras reutilizables.
- Generar diagnósticos y recomendaciones cuando la información disponible lo permita.
- Facilitar el análisis de los datos de consumo y facturación.

### Descripción general

**Perspectiva del producto**

El módulo forma parte de DataMaq Telemetry y está implementado mediante una API desarrollada con FastAPI. Utiliza Python, pdfplumber y DTO para procesar y organizar la información extraída.

**Actores**

- **Usuario o sistema cliente:** envía una factura PDF para su procesamiento.
- **Consumidor del diagnóstico:** solicita la generación de un informe a partir de los datos de una factura procesada.

**Entorno operativo**

- Lenguaje: Python.
- Framework: FastAPI.
- Procesamiento de PDF: pdfplumber.
- Validación y transferencia de datos: DTO y modelos correspondientes.

### Requisitos funcionales

- **RF-01. Recepción de archivos:** el sistema debe permitir recibir facturas eléctricas en formato PDF.
- **RF-02. Validación del formato:** debe verificar que el archivo recibido corresponda a un PDF.
- **RF-03. Validación del tamaño:** debe rechazar archivos vacíos o superiores a 10 MiB.
- **RF-04. Extracción de información:** debe extraer los datos disponibles de las facturas compatibles.
- **RF-05. Identificación de distribuidora:** la implementación del extractor en memoria debe procesar facturas de EDELAP.
- **RF-06. Organización de datos:** debe estructurar la información obtenida mediante `FacturaParseadaDTO`.
- **RF-07. Procesamiento en memoria:** el extractor debe procesar el contenido recibido sin requerir guardar el PDF en disco.
- **RF-08. Generación de diagnóstico:** debe permitir generar un informe a partir de los datos de una factura procesada.
- **RF-09. Evaluación de parámetros:** debe comparar potencias contratadas y registradas cuando esos datos estén disponibles.
- **RF-10. Evaluación del factor de potencia:** debe contemplar el análisis del coseno de phi cuando el dato esté disponible.
- **RF-11. Recomendaciones:** debe generar observaciones y recomendaciones según los parámetros que puedan evaluarse.
- **RF-12. Gestión de errores:** debe informar los errores producidos por archivos inválidos o facturas que no puedan procesarse.

### Requisitos no funcionales

- **RNF-01. Validación:** los archivos deben validarse antes de iniciar su procesamiento.
- **RNF-02. Separación de responsabilidades:** la recepción, extracción y generación del diagnóstico deben mantenerse organizadas en componentes diferenciados.
- **RNF-03. Mantenibilidad:** el código debe permitir realizar modificaciones y mejoras sin afectar innecesariamente otros componentes.
- **RNF-04. Desacoplamiento:** la lógica de negocio debe mantenerse separada de los detalles de infraestructura.
- **RNF-05. Manejo de errores:** los errores deben tratarse de manera controlada.
- **RNF-06. Eficiencia:** el procesamiento del extractor en memoria debe evitar escrituras innecesarias de archivos temporales.
- **RNF-07. Pruebas:** los componentes deben contar con pruebas que permitan verificar su comportamiento.

### Interfaces del sistema

El módulo expone los siguientes endpoints REST:

| Método | Endpoint | Descripción |
|---|---|---|
| POST | `/api/v1/facturas/parsear-pdf` | Recibe y procesa una factura PDF. |
| POST | `/api/v1/facturas/generar-informe` | Genera un diagnóstico a partir de los datos recibidos. |

La comunicación se realiza mediante solicitudes HTTP y datos estructurados.

### Criterios de aceptación

- **CA-01:** el sistema acepta archivos PDF válidos.
- **CA-02:** rechaza archivos que no sean PDF.
- **CA-03:** rechaza archivos vacíos o que superen los 10 MiB.
- **CA-04:** procesa correctamente las facturas EDELAP compatibles con el extractor en memoria.
- **CA-05:** extrae los datos disponibles de período, tarifa, potencias, energía y total de factura.
- **CA-06:** devuelve la información organizada en una estructura de datos.
- **CA-07:** permite generar un diagnóstico a partir de una factura procesada.
- **CA-08:** realiza evaluaciones únicamente cuando dispone de los datos necesarios.
- **CA-09:** genera recomendaciones de acuerdo con los parámetros evaluados.
- **CA-10:** informa adecuadamente los errores de procesamiento.

### Casos de uso principales

**CU-01. Procesar factura eléctrica**

1. El usuario o sistema cliente envía un archivo PDF.
2. El sistema valida el formato, el tamaño y el contenido.
3. El extractor procesa el archivo.
4. Se obtiene la información disponible.
5. Los datos se organizan en un DTO.
6. El sistema devuelve el resultado del procesamiento.

**CU-02. Generar diagnóstico**

1. El sistema cliente envía los datos de una factura procesada.
2. El caso de uso analiza los parámetros disponibles.
3. Evalúa las condiciones que pueden verificarse.
4. Genera observaciones y recomendaciones.
5. Devuelve el diagnóstico correspondiente.

### Restricciones y limitaciones

- El extractor nuevo en memoria está orientado actualmente a facturas EDELAP.
- El proyecto también contiene un parser tradicional con implementaciones diferenciadas para otros formatos, pero esto no significa que el extractor nuevo sea compatible con todas las distribuidoras.
- La información extraída depende del formato y del contenido de cada factura.
- Algunos datos, como el coseno de phi, la potencia máxima registrada y los recargos individuales, no son completados actualmente por el extractor en memoria.
- El diagnóstico depende de la disponibilidad de los parámetros necesarios.
- El valor objetivo de coseno de phi utilizado por el caso de uso es 0,98.
- El cálculo de compensación reactiva es teórico y depende de los datos disponibles.
- No se encuentra implementado el cálculo del ahorro mensual estimado en pesos.
- El extractor en memoria no persiste automáticamente la información ni la asocia a una planta.
- Esta especificación no contempla una solución comercial completa ni un sistema de cobro.

### Evolución futura

Como posibles mejoras se consideran:

- Incorporar y validar nuevos formatos de facturas de otras distribuidoras.
- Ampliar la cantidad de datos extraídos.
- Mejorar los diagnósticos y las recomendaciones.
- Incorporar informes comparativos entre distintos períodos.
- Evaluar cálculos económicos cuando se disponga de información suficiente y validada.
- Analizar alternativas de almacenamiento y seguimiento histórico de facturas.

### Trazabilidad

Los requisitos de este documento se relacionan con los componentes desarrollados para el módulo:

- **Rutas:** `src/infrastructure/fastapi/routes/facturas_router.py`
- **DTO:** `src/application/dtos/factura_dtos.py`
- **Caso de uso de diagnóstico:** `src/application/use_cases/generar_diagnostico_factura.py`
- **Extractor en memoria:** `src/infrastructure/pdfplumber/extractor_factura_en_memoria.py`
- **Parser tradicional:** `src/infrastructure/pdfplumber/parser_factura_distribuidora.py`

Este documento describe el alcance funcional y técnico del módulo de procesamiento y análisis de facturas eléctricas.