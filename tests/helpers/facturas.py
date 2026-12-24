"""tests/helpers/facturas.py — Fixtures de texto/líneas compartidos para tests de facturas (#388).

Los tres `LINEAS_EDELAP_*` copian el formato y el orden de líneas que `pdfplumber` extrae de una factura EDELAP, pero los
datos son INVENTADOS: titular, medidor, números, consumos e importes. Cierran entre sí como en una factura (lecturas x
constante, suma de franjas y suma de subtotales). El repo es público: no pegar acá texto de facturas reales.
"""

from io import BytesIO
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

LINEAS_EDELAP_202411 = """FRANQUEO A PAGAR
LIQUIDACION DE SERVICIOS PUBLICOS CLASE A TRANSLYF SA
R.N.P.S.P. Nro. 180
202411 0020-00012411
Período Nº de Factura
EMPRESA DISTRIBUIDORA LA PLATA S.A.
COOP CLIENTE BETA LIMITADA
Diagonal 80 Nro 1001 I.V.A.: Responsable Inscripto
Titular del Suministro
Ing. Brutos: Exento Ag.Percepcion: 000-123456-7
Calle Ficticia 100 1900 LA PLATA
Remite Sucursal: LA PLATA
Domicilio Postal
Calle Ficticia 200 1900 LA PLATA - Tel.: 4000000
CALLE FICTICIA s/n . Esq 1 Fondo a 2 / Union Cliente Beta
LA PLATA
NIR 0 1234567 01 01/12/2024 Domicilio del suministro
Condición Fiscal: Resp. inscripto CUIT:30000000074 Cond. Ing Br.: Contr. Exento
Indique el número resaltado del renglón superior al momento de
efectuar un reclamo ante nuestras oficinas comerciales
Nº CESP: 35000000000011 Vto.: 07/12/2024 CIIU: 123456
Tipo de tarifa:T5M12 - Media Tension Fecha de emisión: 02/12/2024 Fecha lect. ant.: 01/11/2024 Fecha lect. actual: 01/12/2024 Días: 30
Potencias Contratadas (KW): Punta: Fuera Punta: Transporte Punta: 740.000 Transporte Fuera Punta: 790.000
Consumos de energía (KWh): Excesos de potencias Pond. de cuadros tarif. por unidad:
202405 202406 202407 202408 202409 202410 202411 Punta F. de punta Potencia
Punta: 63594 58284 54072 74448 66546 57636 64170 Valor 0 0 Fecha Días Punta F. Punta
Resto: 159768 153234 126576 197784 149490 161028 200340 Fecha Exceso: 29991231 29991231 1 - 29 6427,2949 5089,3574
Valle: 81576 63828 60444 107028 75672 71316 57744 Fecha de recontratación: 29991231 29991231 2 3 - - 1 0 6801 0 , , 0 0 9 0 4 0 2 0 5394 0 , , 7 0 1 0 8 0 8 0
Total: 304938 275346 241092 379260 291708 289980 322254 30 6439,7549 5099,5361
Consumos de Potencia (KW):
Subsidio al Csmo Energía sin Sub.
Periodos
Descripción de Códigos: Fecha Días Punta Resto Valle Punta Resto Valle
202405 202406 202407 202408 202409 202410 202411
R: Consumo real 1 - 29 5,0948 4,9323 4,8391
E: Consumo estimado Punta: 1012 1012 1024 1031 1096 1073 1017 2 - 1 5,1490 4,9864 4,8932
Fuera Punta: 977 1031 1008 1024 1071 1067 1058 3 - 0 0,0000 0,0000 0,0000
30 5,0966 4,9341 4,8409
Factor de Potencia:
Concepto Punta Valle Resto
Tg. Fi.: 0,442 0,347 0,413
Total de energía activa: 322254KWh
Recargo:
Lecturas
Nº Medidor Concepto: Cte. Consumo Detalle de Facturación Importe:
Anterior: Actual:
100000001 Energia activa punta 85853 89418 18.000 64170 R Cargo Variable Pico Transp. Sin Subsidio 64170 kWh *5.0966$/kWh 327.048,82
100000001 Energia Reactiva Punta 41201 42777 18.000 28368 R Cargo Variable Valle Transp. Sin Subsidio 57744 kWh *4.8409$/kWh 279.532,93
100000001 Energia activa resto 229747 240877 18.000 200340 R Cargo Variable Resto Transp. Sin Subsidio 200340 kWh *4.9341$/kWh 988.497,59
100000001 Energia Reactiva Resto 117430 122027 18.000 82746 R Potencia Pico por Transporte 740kW *6439.755 $/kW 4.765.418,70
Potencia Fuera de Pico por Transporte 790kW *5099.536 $/kW 4.028.633,44
100000001 Energia activa valle 124389 127597 18.000 57744 R
Exceso de Potencia en Pico Transporte 277kW *9658.956 $/kW 2.675.530,81
100000001 Energia Reactiva Valle 48624 49738 18.000 20052 R
Exceso de Potencia Fuera de Pico Transporte 268kW *7649.831 $/kW 2.050.154,71
100000001 Potencia punta 596 565 1.800 1017 R CTT - Art.49 Res MIySP 763/25 193.352,40
100000001 Potencia resto 596 588 1.800 1058 R
100000001 Potencia valle 593 575 1.800 1035 R
Subtotal Por Servicio Eléctrico sin Subsidio 15.308.169,40
SUBTOTAL POR SERVICIO ELECTRICO 15.308.169,40
IVA Responsable Inscripto - Ley Nac 23.349 27.00000% 4.133.205,74
Ley 11.769 Art. 74 0.00100% 153,08
Ley 11.769 Art. 75 6.00000% 918.490,16
Resolucion Gral. 3337/91 DGI 3.00000% 459.245,08
SUBTOTAL IMPUESTOS 5.511.094,06
Tasa de iluminacion municipal - La Plata 58.400,00
SUBTOTAL CARGOS VARIOS EXENTOS 58.400,00
Su gasto diario de electricidad es de $ 503827,23 Vencimientos Recargo
1º 10/12/2024 20.877.663,46
Próximo Vencimiento: 07/01/2025
I.V.A. del recargo: 45035,47 2º 16/12/2024 227.451,85 21.105.115,31
Página nº 1de 1
Remite Sucursal: LA PLATA
Calle Ficticia 200 1900 LA PLATA - Tel.: 4000000
Período: 202411 Nº de factura:0020-00012411
Información Complementaria: Tarifa: T5M12 - Media Tension NIR: 0-1234567-01-01/12/2024
Esta factura incluye Subsidio Estado Nacional por $97240.35 Vencimientos Recargo Importe:
1º 10/12/2024 20.877.663,46
2º 16/12/2024 227.451,85 21.105.115,31
No debe abonarse en banco.""".splitlines()

LINEAS_EDELAP_202312 = """FRANQUEO A PAGAR
LIQUIDACION DE SERVICIOS PUBLICOS CLASE A TRANSLYF SA
R.N.P.S.P. Nro. 180
202312 0020-00012312
Período Nº de Factura
EMPRESA DISTRIBUIDORA LA PLATA S.A.
COOP CLIENTE BETA LIMITADA
Diagonal 80 Nro 1001 I.V.A.: Responsable Inscripto
Titular del Suministro
Ing. Brutos: Exento Ag.Percepcion: 000-123456-7
Calle Ficticia 100 1900 LA PLATA
Remite Sucursal: LA PLATA
Domicilio Postal
Calle Ficticia 200 1900 LA PLATA - Tel.: 4000000
CALLE FICTICIA s/n . Esq 1 Fondo a 2 / Union Cliente Beta
LA PLATA
NIR 0 1234567 01 01/01/2024 Domicilio del suministro
Condición Fiscal: Resp. inscripto CUIT:30000000074 Cond. Ing Br.: Contr. Exento
Indique el número resaltado del renglón superior al momento de
efectuar un reclamo ante nuestras oficinas comerciales
Nº CESP: 35000000000012 Vto.: 07/01/2024 CIIU: 123456
Tipo de tarifa:T5M12 - Media Tension Fecha de emisión: 02/01/2024 Fecha lect. ant.: 01/12/2023 Fecha lect. actual: 01/01/2024 Días: 31
Potencias Contratadas (KW): Punta: Fuera Punta: Transporte Punta: 740.000 Transporte Fuera Punta: 790.000
Consumos de energía (KWh): Excesos de potencias Pond. de cuadros tarif. por unidad:
202306 202307 202308 202309 202310 202311 202312 Punta F. de punta Potencia
Punta: 84582 87930 92448 81000 81810 75870 73782 Valor 0 0 Fecha Días Punta F. Punta
Resto: 146538 208674 213588 142848 197568 155142 187614 Fecha Exceso: 29991231 29991231 1 - 31 1459,7565 1188,2103
Valle: 93114 107460 94104 78300 88902 91512 95688 Fecha de recontratación: 29991231 29991231 2 3 - - 0 0 0 0 , , 0 0 0 0 0 0 0 0 0 0 , , 0 0 0 0 0 0 0 0
Total: 324234 404064 400140 302148 368280 322524 357084 31 1459,7565 1188,2103
Consumos de Potencia (KW):
Subsidio al Csmo Energía sin Sub.
Periodos
Descripción de Códigos: Fecha Días Punta Resto Valle Punta Resto Valle
202306 202307 202308 202309 202310 202311 202312
R: Consumo real 1 - 31 1,6271 1,6266 1,6262
E: Consumo estimado Punta: 968 1030 1010 1035 1003 1012 1042 2 - 0 0,0000 0,0000 0,0000
Fuera Punta: 968 1048 1030 1008 1031 1012 1033 3 - 0 0,0000 0,0000 0,0000
31 1,6271 1,6266 1,6262
Factor de Potencia:
Concepto Punta Valle Resto
Tg. Fi.: 0,477 0,415 0,505
Total de energía activa: 357084KWh
Recargo:
Lecturas
Nº Medidor Concepto: Cte. Consumo Detalle de Facturación Importe:
Anterior: Actual:
100000001 Energia activa punta 68515 72614 18.000 73782 R Cargo Variable Pico Transp. Sin Subsidio 73782 kWh *1.6271$/kWh 120.050,69
100000001 Energia Reactiva Punta 27827 29781 18.000 35172 R Cargo Variable Valle Transp. Sin Subsidio 95688 kWh *1.6262$/kWh 155.607,83
100000001 Energia activa resto 170891 181314 18.000 187614 R Cargo Variable Resto Transp. Sin Subsidio 187614 kWh *1.6266$/kWh 305.172,93
100000001 Energia Reactiva Resto 60239 65506 18.000 94806 R Potencia Pico por Transporte 740kW *1459.756 $/kW 1.080.219,44
Potencia Fuera de Pico por Transporte 790kW *1188.210 $/kW 938.685,90
100000001 Energia activa valle 73231 78547 18.000 95688 R
Exceso de Potencia en Pico Transporte 302kW *2189.635 $/kW 661.269,77
100000001 Energia Reactiva Valle 33730 35935 18.000 39690 R
Exceso de Potencia Fuera de Pico Transporte 243kW *1782.316 $/kW 433.102,79
100000001 Potencia punta 562 579 1.800 1042 R Otros conceptos 18.350,00
100000001 Potencia resto 562 574 1.800 1033 R Ajuste de Interes por mora 4,20
100000001 Potencia valle 551 562 1.800 1012 R CTT - Art.49 Res MIySP 763/25 71.416,80
Subtotal Por Servicio Eléctrico sin Subsidio 3.783.880,35
SUBTOTAL POR SERVICIO ELECTRICO 3.783.880,35
IVA Responsable Inscripto - Ley Nac 23.349 27.00000% 1.021.647,69
Ley 11.769 Art. 74 0.00100% 37,84
Ley 11.769 Art. 75 6.00000% 227.032,82
Resolucion Gral. 3337/91 DGI 3.00000% 113.516,41
SUBTOTAL IMPUESTOS 1.362.234,76
Tasa de iluminacion municipal - La Plata 11.000,00
SUBTOTAL CARGOS VARIOS EXENTOS 11.000,00
Su gasto diario de electricidad es de $ 119164,82 Vencimientos Recargo
1º 10/01/2024 5.157.115,11
Próximo Vencimiento: 07/02/2024
I.V.A. del recargo: 8878,70 2º 15/01/2024 44.841,92 5.201.957,03
Página nº 1de 1
Remite Sucursal: LA PLATA
Calle Ficticia 200 1900 LA PLATA - Tel.: 4000000
Período: 202312 Nº de factura:0020-00012312
Información Complementaria: Tarifa: T5M12 - Media Tension NIR: 0-1234567-01-01/01/2024
Esta factura incluye Subsidio Estado Nacional por $0 Vencimientos Recargo Importe:
1º 10/01/2024 5.157.115,11
2º 15/01/2024 44.841,92 5.201.957,03
No debe abonarse en banco.""".splitlines()

LINEAS_EDELAP_202402 = """FRANQUEO A PAGAR
LIQUIDACION DE SERVICIOS PUBLICOS CLASE A TRANSLYF SA
R.N.P.S.P. Nro. 180
202402 0020-00012402
Período Nº de Factura
EMPRESA DISTRIBUIDORA LA PLATA S.A.
COOP CLIENTE BETA LIMITADA
Diagonal 80 Nro 1001 I.V.A.: Responsable Inscripto
Titular del Suministro
Ing. Brutos: Exento Ag.Percepcion: 000-123456-7
Calle Ficticia 100 1900 LA PLATA
Remite Sucursal: LA PLATA
Domicilio Postal
Calle Ficticia 200 1900 LA PLATA - Tel.: 4000000
CALLE FICTICIA s/n . Esq 1 Fondo a 2 / Union Cliente Beta
LA PLATA
NIR 0 1234567 01 01/03/2024 Domicilio del suministro
Condición Fiscal: Resp. inscripto CUIT:30000000074 Cond. Ing Br.: Contr. Exento
Indique el número resaltado del renglón superior al momento de
efectuar un reclamo ante nuestras oficinas comerciales
Nº CESP: 35000000000013 Vto.: 07/03/2024 CIIU: 123456
Tipo de tarifa:T5M12 - Media Tension Fecha de emisión: 01/03/2024 Fecha lect. ant.: 01/02/2024 Fecha lect. actual: 01/03/2024 Días: 29
Potencias Contratadas (KW): Punta: Fuera Punta: Transporte Punta: 740.000 Transporte Fuera Punta: 790.000
Consumos de energía (KWh): Excesos de potencias Pond. de cuadros tarif. por unidad:
202308 202309 202310 202311 202312 202401 202402 Punta F. de punta Potencia
Punta: 92448 81000 81810 75870 73782 74394 45594 Valor 0 0 Fecha Días Punta F. Punta
Resto: 213588 142848 197568 155142 187614 168714 108846 Fecha Exceso: 29991231 29991231 1 - 29 1630,3042 1188,2103
Valle: 94104 78300 88902 91512 95688 86472 54846 Fecha de recontratación: 29991231 29991231 2 3 - - 0 0 0 0 , , 0 0 0 0 0 0 0 0 0 0 , , 0 0 0 0 0 0 0 0
Total: 400140 302148 368280 322524 357084 329580 209286 29 1630,3042 1188,2103
Consumos de Potencia (KW):
Subsidio al Csmo Energía sin Sub.
Periodos
Descripción de Códigos: Fecha Días Punta Resto Valle Punta Resto Valle
202308 202309 202310 202311 202312 202401 202402
R: Consumo real 1 - 29 3,4217 3,3098 3,2457
E: Consumo estimado Punta: 1010 1035 1003 1012 1042 1008 493 2 - 0 0,0000 0,0000 0,0000
Fuera Punta: 1030 1008 1031 1012 1033 1035 513 3 - 0 0,0000 0,0000 0,0000
29 3,4217 3,3098 3,2457
Factor de Potencia:
Concepto Punta Valle Resto
Tg. Fi.: 0,212 0,177 0,193
Total de energía activa: 209286KWh
Recargo:
Lecturas
Nº Medidor Concepto: Cte. Consumo Detalle de Facturación Importe:
Anterior: Actual:
100000001 Energia activa punta 61119 63652 18.000 45594 R Cargo Variable Pico Transp. Sin Subsidio 45594 kWh *3.4217$/kWh 156.008,99
100000001 Energia activa punta 61119 61119 18.000 0 R Cargo Variable Valle Transp. Sin Subsidio 54846 kWh *3.2457$/kWh 178.013,66
100000001 Energia Reactiva Punta 39500 40036 18.000 9648 R Cargo Variable Resto Transp. Sin Subsidio 108846 kWh *3.3098$/kWh 360.258,49
100000001 Energia Reactiva Punta 39500 39500 18.000 0 R Potencia Pico por Transporte 740kW *1630.304 $/kW 1.206.424,96
Potencia Fuera de Pico por Transporte 790kW *1188.210 $/kW 938.685,90
100000001 Energia activa resto 140191 146238 18.000 108846 R
Ajuste de Interes por mora 121.480,35
100000001 Energia activa resto 140191 140191 18.000 0 R
CTT - Art.49 Res MIySP 763/25 41.857,20
100000001 Energia Reactiva Resto 93817 94984 18.000 21006 R
100000001 Energia Reactiva Resto 93817 93817 18.000 0 R
100000001 Energia activa valle 70574 73621 18.000 54846 R
100000001 Energia activa valle 70574 70574 18.000 0 R
100000001 Energia Reactiva Valle 45189 45727 18.000 9684 R
100000001 Energia Reactiva Valle 45189 45189 18.000 0 R
100000001 Potencia punta 0 274 1.800 493 R
100000001 Potencia punta 560 0 1.800 0 R
100000001 Potencia resto 0 285 1.800 513 R
100000001 Potencia resto 575 0 1.800 0 R
100000001 Potencia valle 0 274 1.800 493 R
100000001 Potencia valle 562 0 1.800 0 R
Subtotal Por Servicio Eléctrico sin Subsidio 3.002.729,55
SUBTOTAL POR SERVICIO ELECTRICO 3.002.729,55
IVA Responsable Inscripto - Ley Nac 23.349 27.00000% 810.736,98
Ley 11.769 Art. 74 0.00100% 30,03
Ley 11.769 Art. 75 6.00000% 180.163,77
Resolucion Gral. 3337/91 DGI 3.00000% 90.081,89
Su gasto diario de electricidad es de $ 97910,07 Vencimientos Recargo
1º ******** ********
Próximo Vencimiento: ********
I.V.A. del recargo: ******** 2º ******** ******** ********
Página nº 1de 2
Remite Sucursal: LA PLATA
Calle Ficticia 200 1900 LA PLATA - Tel.: 4000000
Período: 202402 Nº de factura:0020-00012402
Información Complementaria: Tarifa: T5M12 - Media Tension NIR: 0-1234567-01-01/03/2024
Esta factura incluye Subsidio Estado Nacional por $0 Vencimientos Recargo Importe:
1º ******** ********
2º ******** ******** ********
No debe abonarse en banco.
FRANQUEO A PAGAR
LIQUIDACION DE SERVICIOS PUBLICOS CLASE A TRANSLYF SA
R.N.P.S.P. Nro. 180
202402 0020-00012402
Período Nº de Factura
EMPRESA DISTRIBUIDORA LA PLATA S.A.
COOP CLIENTE BETA LIMITADA
Diagonal 80 Nro 1001 I.V.A.: Responsable Inscripto
Titular del Suministro
Ing. Brutos: Exento Ag.Percepcion: 000-123456-7
Calle Ficticia 100 1900 LA PLATA
Remite Sucursal: LA PLATA
Domicilio Postal
Calle Ficticia 200 1900 LA PLATA - Tel.: 4000000
CALLE FICTICIA s/n . Esq 1 Fondo a 2 / Union Cliente Beta
LA PLATA
NIR 0 1234567 01 01/03/2024 Domicilio del suministro
Condición Fiscal: Resp. inscripto CUIT:30000000074 Cond. Ing Br.: Contr. Exento
Indique el número resaltado del renglón superior al momento de
efectuar un reclamo ante nuestras oficinas comerciales
Nº CESP: 35000000000013 Vto.: 07/03/2024 CIIU: 123456
Tipo de tarifa:T5M12 - Media Tension Fecha de emisión: 01/03/2024 Fecha lect. ant.: 01/02/2024 Fecha lect. actual: 01/03/2024 Días: 29
Potencias Contratadas (KW): Punta: Fuera Punta: Transporte Punta: 740.000 Transporte Fuera Punta: 790.000
Consumos de energía (KWh): Excesos de potencias Pond. de cuadros tarif. por unidad:
202308 202309 202310 202311 202312 202401 202402 Punta F. de punta Potencia
Punta: 92448 81000 81810 75870 73782 74394 45594 Valor 0 0 Fecha Días Punta F. Punta
Resto: 213588 142848 197568 155142 187614 168714 108846 Fecha Exceso: 29991231 29991231 1 - 29 1630,3042 1188,2103
Valle: 94104 78300 88902 91512 95688 86472 54846 Fecha de recontratación: 29991231 29991231 2 3 - - 0 0 0 0 , , 0 0 0 0 0 0 0 0 0 0 , , 0 0 0 0 0 0 0 0
Total: 400140 302148 368280 322524 357084 329580 209286 29 1630,3042 1188,2103
Consumos de Potencia (KW):
Subsidio al Csmo Energía sin Sub.
Periodos
Descripción de Códigos: Fecha Días Punta Resto Valle Punta Resto Valle
202308 202309 202310 202311 202312 202401 202402
R: Consumo real 1 - 29 3,4217 3,3098 3,2457
E: Consumo estimado Punta: 1010 1035 1003 1012 1042 1008 493 2 - 0 0,0000 0,0000 0,0000
Fuera Punta: 1030 1008 1031 1012 1033 1035 513 3 - 0 0,0000 0,0000 0,0000
29 3,4217 3,3098 3,2457
Factor de Potencia:
Concepto Punta Valle Resto
Tg. Fi.: 0,212 0,177 0,193
Total de energía activa: 209286KWh
Recargo:
Lecturas
Nº Medidor Concepto: Cte. Consumo Detalle de Facturación Importe:
Anterior: Actual:
SUBTOTAL IMPUESTOS 1.081.012,67
Tasa de iluminacion municipal - La Plata 28.000,00
SUBTOTAL CARGOS VARIOS EXENTOS 28.000,00
Su gasto diario de electricidad es de $ 97910,07 Vencimientos Recargo
1º 11/03/2024 4.111.742,22
Próximo Vencimiento: 08/04/2024
I.V.A. del recargo: 7225,29 2º 18/03/2024 36.491,36 4.148.233,58
Página nº 2de 2
Remite Sucursal: LA PLATA
Calle Ficticia 200 1900 LA PLATA - Tel.: 4000000
Período: 202402 Nº de factura:0020-00012402
Información Complementaria: Tarifa: T5M12 - Media Tension NIR: 0-1234567-01-01/03/2024
Esta factura incluye Subsidio Estado Nacional por $0 Vencimientos Recargo Importe:
1º 11/03/2024 4.111.742,22
2º 18/03/2024 36.491,36 4.148.233,58
No debe abonarse en banco.""".splitlines()


def _variante(lineas: list[str], viejo: str, nuevo: str | None) -> list[str]:
    """Deriva del fixture literal una variante que cambia (o quita, con `nuevo=None`) UN token
    puntual; el resto del texto no cambia."""
    tocadas = [i for i, linea in enumerate(lineas) if viejo in linea]
    assert len(tocadas) == 1, f"'{viejo}' tiene que estar en una sola línea del fixture"
    i = tocadas[0]
    if nuevo is None:
        return lineas[:i] + lineas[i + 1 :]
    return [*lineas[:i], lineas[i].replace(viejo, nuevo), *lineas[i + 1 :]]


TEXTO_FACTURA_EDELAP = """
    Período:
    202411 Nº de factura
    Transporte Punta: 500.000 Transporte Fuera Punta: 450.000
    Potencia punta 596 565 1.800 1017 R
    Potencia resto 605 800 1.000 800 R
    Potencia valle 605 750 1.000 750 R
    Nº de factura: 123456-1
    Tipo de tarifa: T3
    Días: 30
    Vencimientos Recargo
    1º 10/12/2024 20.877.663,46
    """

ENERGIA_SIMULADA = SimpleNamespace(
    total_kwh=150000.0,
    reactiva_punta_kvarh=11000.0,
    reactiva_resto_kvarh=8000.0,
    reactiva_valle_kvarh=5000.0,
)


LINEAS_PDF_ESCANEADO = (
    "FACTURA DE ENERGIA ELECTRICA",
    "Cliente numero 12345678 Periodo octubre 2026",
    "Potencia contratada 150 kW Potencia registrada 132 kW",
    "Total a pagar 1500 pesos vencimiento 15 de noviembre",
)


def pdf_escaneado_de_prueba(lineas: tuple[str, ...] = LINEAS_PDF_ESCANEADO) -> bytes:
    """PDF de una página que contiene solo una imagen: no tiene texto nativo."""
    imagen = Image.new("RGB", (1700, 140 + 90 * len(lineas)), "white")
    lapiz = ImageDraw.Draw(imagen)
    fuente = ImageFont.load_default(size=40)
    for numero, linea in enumerate(lineas):
        lapiz.text((60, 60 + 90 * numero), linea, fill="black", font=fuente)
    contenido = BytesIO()
    imagen.save(contenido, format="PDF", resolution=200)
    return contenido.getvalue()
