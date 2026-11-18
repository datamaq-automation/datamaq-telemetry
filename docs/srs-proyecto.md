# SRS — Especificación de Requisitos de Software
## DataMaq Telemetry

**Versión:** 1.0 — Documento para revisión del proyecto integrador

**Tipo de sistema:** Plataforma de monitoreo, gestión y análisis de telemetría eléctrica.

---

## 1. Introducción

### 1.1. Propósito

Este documento especifica los requisitos funcionales y no funcionales de DataMaq Telemetry. Su finalidad es describir las capacidades del sistema, delimitar su alcance, establecer condiciones de calidad y servir como referencia para el desarrollo, las pruebas y la evolución del producto.

### 1.2. Alcance

DataMaq Telemetry es una plataforma backend orientada a centralizar y gestionar información eléctrica proveniente de dispositivos de medición.

El sistema contempla:
- Recepción y procesamiento de datos de telemetría.
- Organización de información por organizaciones, plantas y áreas o procesos.
- Gestión de dispositivos y mediciones.
- Consulta de información mediante API REST.
- Comunicación en tiempo real mediante WebSockets.
- Gestión de alertas.
- Autenticación, autorización y aislamiento organizacional.
- Procesamiento de facturas eléctricas y generación de diagnósticos técnicos.

El módulo de facturas incorpora un flujo de extracción en memoria, independiente de la persistencia histórica y de la asociación obligatoria con una planta.

### 1.3. Objetivos

1. Centralizar información eléctrica de distintas instalaciones y dispositivos.
2. Facilitar el seguimiento de mediciones y alertas.
3. Proporcionar información estructurada para apoyar decisiones técnicas y operativas.
4. Incorporar herramientas de procesamiento y análisis de facturas eléctricas.
5. Mantener una arquitectura que permita evolucionar e integrar nuevas funcionalidades.

---

## 2. Descripción general

### 2.1. Perspectiva del producto

DataMaq Telemetry es una plataforma backend desarrollada con Python y FastAPI. Su arquitectura contempla distintos mecanismos de comunicación e integración:

- MQTT para la recepción de información de dispositivos.
- Mosquitto como broker MQTT documentado.
- MySQL/MariaDB para la persistencia.
- API REST para exponer funcionalidades.
- WebSockets para comunicación en tiempo real.

La información se organiza mediante una estructura jerárquica que contempla organizaciones, plantas, áreas o procesos y dispositivos.

### 2.2. Actores

| Actor | Descripción |
|---|---|
| Administrador | Gestiona usuarios, permisos y recursos dentro de su ámbito autorizado. |
| Usuario operativo | Consulta información de dispositivos, mediciones y alertas. |
| Responsable técnico o energético | Utiliza la información disponible para analizar el comportamiento eléctrico. |
| Dispositivo de medición | Transmite información eléctrica a la plataforma. |
| Sistema externo | Consume los servicios expuestos mediante las interfaces de integración. |

Los permisos concretos de cada perfil se rigen por la matriz de roles y permisos del proyecto.

### 2.3. Entorno tecnológico

- Lenguaje: Python.
- Framework backend: FastAPI.
- Comunicación con dispositivos: MQTT.
- Broker: Mosquitto.
- Persistencia: MySQL/MariaDB.
- Comunicación en tiempo real: WebSockets.
- Procesamiento de PDF: pdfplumber.

---

## 3. Requisitos funcionales

Los requisitos se identifican mediante códigos para facilitar su trazabilidad con los componentes y las pruebas.

### 3.1. Organizaciones, instalaciones y dispositivos

**RF-01. Organización jerárquica**

El sistema debe organizar los recursos mediante una estructura de organizaciones, plantas y áreas o procesos.

**RF-02. Gestión de dispositivos**

El sistema debe contemplar la gestión de dispositivos de medición asociados a la estructura organizacional.

### 3.2. Telemetría y comunicación

**RF-03. Recepción de telemetría**

El sistema debe recibir información transmitida por dispositivos de medición mediante MQTT.

**RF-04. Procesamiento de mediciones**

El sistema debe procesar los datos recibidos y disponer de información estructurada para su utilización.

**RF-05. Persistencia de mediciones**

El sistema debe almacenar la información de telemetría contemplada por el modelo de datos.

**RF-06. Consulta de información**

El sistema debe exponer servicios REST para consultar información de dispositivos y telemetría.

**RF-07. Comunicación en tiempo real**

El sistema debe ofrecer mecanismos de comunicación mediante WebSockets.

### 3.3. Alertas y seguridad

**RF-08. Gestión de alertas**

El sistema debe contemplar la gestión de alertas relacionadas con el comportamiento de dispositivos y mediciones.

**RF-09. Consulta de alertas**

El sistema debe permitir consultar las alertas disponibles de acuerdo con los permisos del usuario.

**RF-10. Autenticación**

El sistema debe disponer de mecanismos de autenticación para proteger las funcionalidades correspondientes.

**RF-11. Autorización**

El sistema debe aplicar permisos de acceso según los roles y el contexto organizacional.

**RF-12. Aislamiento organizacional**

El sistema debe impedir que un usuario acceda a información de organizaciones para las cuales no posee autorización.

### 3.4. Procesamiento de facturas eléctricas

**RF-13. Recepción de archivos**

El sistema debe permitir recibir facturas en formato PDF mediante el endpoint de procesamiento correspondiente.

**RF-14. Validación de documentos**

El sistema debe validar el tipo de contenido, el tamaño y la posibilidad de procesar el archivo. El flujo relevado establece un límite máximo de 10 MiB.

**RF-15. Extracción de información**

El extractor en memoria debe identificar información de facturas EDELAP. Entre los datos contemplados se encuentran:
- Distribuidora.
- Período de facturación.
- Número de factura.
- Tarifa.
- Potencias contratadas y registradas por franja, cuando están disponibles.
- Energía activa y reactiva.
- Días facturados.
- Total a pagar.

**RF-16. Procesamiento en memoria**

El extractor debe procesar el contenido del PDF directamente desde bytes, sin requerir su escritura en disco ni una asociación obligatoria con una planta.

**RF-17. Representación estructurada**

El resultado de la extracción debe representarse mediante `FacturaParseadaDTO`, independiente de la entidad de persistencia histórica de facturas.

**RF-18. Generación de diagnóstico**

El sistema debe disponer de un caso de uso que genere un diagnóstico técnico y económico a partir de un DTO de factura.

**RF-19. Evaluación de potencias**

El diagnóstico debe comparar las potencias registradas con las contratadas cuando dispone de los datos correspondientes.

**RF-20. Evaluación del factor de potencia**

El diagnóstico debe evaluar el factor de potencia cuando está disponible y utilizar 0,98 como objetivo de referencia.

**RF-21. Manejo de errores**

El sistema debe informar errores controlados ante documentos vacíos, ilegibles, sin texto extraíble o no compatibles con el extractor.

---

## 4. Requisitos no funcionales

**RNF-01. Seguridad**

El sistema debe proteger las funcionalidades que requieren autenticación y autorización.

**RNF-02. Aislamiento de información**

La información de cada organización debe mantenerse aislada de la correspondiente a otras organizaciones.

**RNF-03. Protección de comunicaciones**

Las comunicaciones y credenciales deben gestionarse mediante mecanismos de protección adecuados al entorno de despliegue.

**RNF-04. Separación de responsabilidades**

La arquitectura debe mantener separadas las responsabilidades de dominio, aplicación e infraestructura.

**RNF-05. Desacoplamiento**

Los casos de uso deben evitar dependencias innecesarias de mecanismos de persistencia o infraestructura cuando su responsabilidad no lo requiera.

**RNF-06. Mantenibilidad**

El código debe facilitar la evolución de funcionalidades y la modificación independiente de componentes.

**RNF-07. Validación de datos**

La información recibida debe validarse antes de su procesamiento o utilización.

**RNF-08. Manejo explícito de errores**

Los errores deben gestionarse de forma explícita, evitando fallos silenciosos y permitiendo su diagnóstico.

**RNF-09. Calidad y pruebas**

Las funcionalidades deben contar con pruebas automatizadas acordes con sus responsabilidades y niveles arquitectónicos.

**RNF-10. Uso eficiente de recursos**

El procesamiento de facturas en memoria debe limitar el tamaño de los documentos y evitar escrituras innecesarias en disco.

**RNF-11. Comunicación en tiempo real**

La plataforma debe disponer de mecanismos de comunicación que permitan transmitir información sin depender exclusivamente de consultas periódicas a la API REST.

---

## 5. Interfaces externas

### 5.1. Comunicación con dispositivos

La plataforma utiliza MQTT para recibir información transmitida por los dispositivos de medición compatibles.

### 5.2. API REST

Los servicios de la plataforma se organizan bajo el prefijo `/api/v1/`.

Endpoints relevados del módulo de facturas:

- `POST /api/v1/facturas/parsear-pdf`
- `POST /api/v1/facturas/generar-informe`

### 5.3. WebSockets

La plataforma contempla comunicación en tiempo real mediante la ruta `/ws/live`.

### 5.4. Procesamiento documental

El módulo de facturas utiliza pdfplumber para extraer información textual de documentos PDF. El flujo nuevo procesa los bytes del documento en memoria y devuelve información estructurada.

---

## 6. Criterios de aceptación

| ID | Criterio |
|---|---|
| CA-01 | Una medición válida puede recibirse y procesarse mediante el flujo de telemetría. |
| CA-02 | La información disponible puede consultarse mediante los servicios correspondientes. |
| CA-03 | La plataforma ofrece comunicación mediante WebSockets. |
| CA-04 | Un usuario sin autorización no puede acceder a información de otra organización. |
| CA-05 | Una factura EDELAP legible y dentro del límite permitido puede procesarse en memoria. |
| CA-06 | Un archivo vacío, excesivo, ilegible o no compatible genera un error controlado. |
| CA-07 | La extracción devuelve un DTO con los campos que pudieron identificarse. |
| CA-08 | El diagnóstico informa cuando faltan datos necesarios para una evaluación. |
| CA-09 | El diagnóstico evalúa excesos de potencia cuando dispone de valores contratados y registrados. |
| CA-10 | El diagnóstico evalúa el factor de potencia cuando recibe un valor válido. |
| CA-11 | El procesamiento en memoria no requiere asociar obligatoriamente la factura a una planta ni persistir el documento. |

Los criterios deberán vincularse con las pruebas automatizadas correspondientes para completar su validación.

---

## 7. Casos de uso principales

### CU-01. Recepción de telemetría

**Actor:** Dispositivo de medición.

1. El dispositivo transmite información mediante MQTT.
2. La plataforma recibe el mensaje.
3. El sistema procesa la información.
4. Los datos se gestionan según el flujo de persistencia correspondiente.

**Resultado esperado:** la medición queda disponible para los mecanismos de consulta previstos.

### CU-02. Consulta de telemetría

**Actor:** Usuario autorizado.

1. El usuario solicita información de una instalación.
2. El sistema verifica los permisos correspondientes.
3. El sistema consulta los datos disponibles.
4. La API devuelve la información autorizada.

**Resultado esperado:** el usuario accede a la información correspondiente a su ámbito de autorización.

### CU-03. Procesamiento de factura

**Actor:** Consumidor autorizado del servicio.

1. Se envía un archivo PDF al endpoint de procesamiento.
2. El sistema valida el tipo y el tamaño.
3. El contenido se procesa en memoria.
4. El extractor identifica los datos disponibles.
5. El sistema devuelve un DTO estructurado.

**Resultado esperado:** se obtiene información de una factura EDELAP soportada, sin necesidad de persistir el documento.

### CU-04. Generación de diagnóstico

**Actor:** Consumidor del servicio.

1. Se proporciona un DTO de factura.
2. El caso de uso evalúa los datos disponibles.
3. Se analizan las potencias y el factor de potencia cuando corresponde.
4. Se generan parámetros técnicos y recomendaciones.
5. Se devuelve un diagnóstico estructurado.

**Resultado esperado:** se obtiene un diagnóstico acorde con los datos disponibles, indicando las limitaciones cuando corresponda.

---

## 8. Restricciones y limitaciones conocidas

1. El extractor nuevo en memoria contempla actualmente facturas EDELAP.
2. Los parsers tradicionales y el extractor en memoria tienen responsabilidades y entradas diferentes.
3. La presencia de EDENOR y EDESUR en una tabla de normalización no demuestra que existan extractores operativos para esas distribuidoras.
4. Los resultados del diagnóstico dependen de los campos presentes en el DTO.
5. El extractor en memoria no completa actualmente todos los campos que el diagnóstico puede utilizar, como factor de potencia, potencia máxima registrada y recargos individuales.
6. El cálculo de compensación reactiva requiere información adicional y representa una estimación teórica, no un ahorro garantizado.
7. El campo de ahorro mensual estimado no cuenta actualmente con un cálculo implementado en el caso de uso relevado.
8. El procesamiento en memoria no implica almacenamiento histórico ni asociación automática con una planta.

---

## 9. Evolución futura

Se consideran posibles líneas de evolución, sujetas a priorización y validación:

- Incorporar soporte de extracción para nuevas distribuidoras.
- Ampliar los campos extraídos para enriquecer los diagnósticos.
- Mejorar la precisión de los análisis técnicos y económicos.
- Evaluar mecanismos complementarios de reconocimiento documental cuando la extracción textual no sea suficiente.
- Integrar los resultados del procesamiento de facturas con otros módulos de la plataforma, si se define ese alcance.
- Incorporar cálculos económicos adicionales cuando existan datos y criterios de estimación validados.

Estas propuestas no deben interpretarse como funcionalidades ya implementadas.

---

## 10. Trazabilidad y mantenimiento

Cada requisito deberá relacionarse progresivamente con:

- El componente o caso de uso responsable.
- Las pruebas automatizadas que verifican su comportamiento.
- Su estado de implementación.
- Las modificaciones aprobadas durante la evolución del proyecto.

**Estado del documento:** versión de trabajo para revisión técnica y validación con el repositorio y el equipo de desarrollo.
