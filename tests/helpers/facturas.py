"""tests/helpers/facturas.py — Fixtures de texto/líneas compartidos para tests de facturas (#388)."""

from io import BytesIO
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

LINEAS_EDELAP_202411 = """FRANQUEO A PAGAR
LIQUIDACION DE SERVICIOS PUBLICOS CLASE A TRANSLYF SA
R.N.P.S.P. Nro. 180
202411 0020-01988580
Período Nº de Factura
EMPRESA DISTRIBUIDORA LA PLATA S.A.
COOP UNION PAPELERA PLATENSE LIMITADA
Diagonal 80 Nro 1001 I.V.A.: Responsable Inscripto
Titular del Suministro
Ing. Brutos: Exento Ag.Percepcion: 000-650839-6
514 s/n Cno Centenario 1901 RINGUELET
Remite Sucursal: CITY BELL
Domicilio Postal
14 364 1896 CITY BELL - Tel.: 4722923
CAMINO CENTENARIO s/n . Esq 515 Fondo a 12 / Union Papelera Platense
Ringu GONNET
NIR 0 3512065 01 01/12/2024 Domicilio del suministro
Condición Fiscal: Resp. inscripto CUIT:30707619089 Cond. Ing Br.: Contr. Exento
Indique el número resaltado del renglón superior al momento de
efectuar un reclamo ante nuestras oficinas comerciales
Nº CESP: 35489005515808 Vto.: 07/12/2024 CIIU: 210102
Tipo de tarifa:T5M12 - Media Tension Fecha de emisión: 02/12/2024 Fecha lect. ant.: 01/11/2024 Fecha lect. actual: 01/12/2024 Días: 30
Potencias Contratadas (KW): Punta: Fuera Punta: Transporte Punta: 800.000 Transporte Fuera Punta: 850.000
Consumos de energía (KWh): Excesos de potencias Pond. de cuadros tarif. por unidad:
202405 202406 202407 202408 202409 202410 202411 Punta F. de punta Potencia
Punta: 67230 65790 58626 83394 70002 64854 68310 Valor 0 0 Fecha Días Punta F. Punta
Resto: 168102 171216 135900 198108 154206 159066 187506 Fecha Exceso: 29991231 29991231 1 - 29 6427,2949 5089,3574
Valle: 76032 68148 64278 102222 76284 77040 59994 Fecha de recontratación: 29991231 29991231 2 3 - - 1 0 6801 0 , , 0 0 9 0 4 0 2 0 5394 0 , , 7 0 1 0 8 0 8 0
Total: 311364 305154 258804 383724 300492 300960 315810 30 6439,7549 5099,5361
Consumos de Potencia (KW):
Subsidio al Csmo Energía sin Sub.
Periodos
Descripción de Códigos: Fecha Días Punta Resto Valle Punta Resto Valle
202405 202406 202407 202408 202409 202410 202411
R: Consumo real 1 - 29 5,0948 4,9323 4,8391
E: Consumo estimado Punta: 1040 1057 1048 1055 1145 1089 1049 2 - 1 5,1490 4,9864 4,8932
Fuera Punta: 1021 1071 1044 1048 1103 1107 1082 3 - 0 0,0000 0,0000 0,0000
30 5,0966 4,9341 4,8409
Factor de Potencia:
Concepto Punta Valle Resto
Tg. Fi.: 0,432 0,387 0,444
Total de energía activa: 315810KWh
Recargo:
Lecturas
Nº Medidor Concepto: Cte. Consumo Detalle de Facturación Importe:
Anterior: Actual:
241609298 Energia activa punta 128325 132120 18.000 68310 R Cargo Variable Pico Transp. Sin Subsidio 68310 kWh *5.0966$/kWh 348.149,84
241609298 Energia Reactiva Punta 59057 60698 18.000 29538 R Cargo Variable Valle Transp. Sin Subsidio 59994 kWh *4.8409$/kWh 290.422,51
241609298 Energia activa resto 298123 308540 18.000 187506 R Cargo Variable Resto Transp. Sin Subsidio 187506 kWh *4.9341$/kWh 925.171,12
241609298 Energia Reactiva Resto 133858 138486 18.000 83304 R Potencia Pico por Transporte 800kW *6439.755 $/kW 5.151.803,74
Potencia Fuera de Pico por Transporte 850kW *5099.536 $/kW 4.334.605,73
241609298 Energia activa valle 143516 146849 18.000 59994 R
Exceso de Potencia en Pico Transporte 249kW *9658.956 $/kW 2.405.080,17
241609298 Energia Reactiva Valle 66014 67303 18.000 23202 R
Exceso de Potencia Fuera de Pico Transporte 232kW *7649.831 $/kW 1.774.760,73
241609298 Potencia punta 605 583 1.800 1049 R CTT - Art.49 Res MIySP 763/25 189.486,00
241609298 Potencia resto 605 601 1.800 1082 R
241609298 Potencia valle 615 596 1.800 1073 R
Subtotal Por Servicio Eléctrico sin Subsidio 15.419.479,84
SUBTOTAL POR SERVICIO ELECTRICO 15.419.479,84
IVA Responsable Inscripto - Ley Nac 23.349 27.00000% 4.163.259,56
Ley 11.769 Art. 74 0.00100% 154,19
Ley 11.769 Art. 75 6.00000% 925.168,79
Resolucion Gral. 3337/91 DGI 3.00000% 462.584,40
SUBTOTAL IMPUESTOS 5.551.166,94
Tasa de iluminacion municipal - La Plata 61.090,00
SUBTOTAL CARGOS VARIOS EXENTOS 61.090,00
Su gasto diario de electricidad es de $ 507666,47 Vencimientos Recargo
1º 10/12/2024 21.031.736,78
Próximo Vencimiento: 07/01/2025
I.V.A. del recargo: 43756,51 2º 16/12/2024 220.404,79 21.252.141,57
Página nº 1de 1
Remite Sucursal: CITY BELL
14 364 1896 CITY BELL - Tel.: 4722923
Período: 202411 Nº de factura:0020-01988580
Información Complementaria: Tarifa: T5M12 - Media Tension NIR: 0-3512065-01-01/12/2024
Esta factura incluye Subsidio Estado Nacional por $108151.09 Vencimientos Recargo Importe:
1º 10/12/2024 21.031.736,78
2º 16/12/2024 220.404,79 21.252.141,57
No debe abonarse en banco.""".splitlines()

LINEAS_EDELAP_202312 = """FRANQUEO A PAGAR
LIQUIDACION DE SERVICIOS PUBLICOS CLASE A TRANSLYF SA
R.N.P.S.P. Nro. 180
202312 0020-01719216
Período Nº de Factura
EMPRESA DISTRIBUIDORA LA PLATA S.A.
COOP UNION PAPELERA PLATENSE LIMITADA
Diagonal 80 Nro 1001 I.V.A.: Responsable Inscripto
Titular del Suministro
Ing. Brutos: Exento Ag.Percepcion: 000-650839-6
514 s/n Cno Centenario 1901 RINGUELET
Remite Sucursal: CITY BELL
Domicilio Postal
14 364 1896 CITY BELL - Tel.: 4722923
CAMINO CENTENARIO s/n . Esq 515 Fondo a 12 / Union Papelera Platense
Ringu GONNET
NIR 0 3512065 01 01/01/2024 Domicilio del suministro
Condición Fiscal: Resp. inscripto CUIT:30707619089 Cond. Ing Br.: Contr. Exento
Indique el número resaltado del renglón superior al momento de
efectuar un reclamo ante nuestras oficinas comerciales
Nº CESP: 34529005018003 Vto.: 07/01/2024 CIIU: 210102
Tipo de tarifa:T5M12 - Media Tension Fecha de emisión: 02/01/2024 Fecha lect. ant.: 01/12/2023 Fecha lect. actual: 01/01/2024 Días: 31
Potencias Contratadas (KW): Punta: Fuera Punta: Transporte Punta: 800.000 Transporte Fuera Punta: 850.000
Consumos de energía (KWh): Excesos de potencias Pond. de cuadros tarif. por unidad:
202306 202307 202308 202309 202310 202311 202312 Punta F. de punta Potencia
Punta: 84330 96948 91836 77886 87048 72072 76914 Valor 0 0 Fecha Días Punta F. Punta
Resto: 166230 212904 217206 165690 191898 160092 191304 Fecha Exceso: 29991231 29991231 1 - 31 1459,7565 1188,2103
Valle: 92772 109368 103680 89982 94230 85320 90954 Fecha de recontratación: 29991231 29991231 2 3 - - 0 0 0 0 , , 0 0 0 0 0 0 0 0 0 0 , , 0 0 0 0 0 0 0 0
Total: 343332 419220 412722 333558 373176 317484 359172 31 1459,7565 1188,2103
Consumos de Potencia (KW):
Subsidio al Csmo Energía sin Sub.
Periodos
Descripción de Códigos: Fecha Días Punta Resto Valle Punta Resto Valle
202306 202307 202308 202309 202310 202311 202312
R: Consumo real 1 - 31 1,6271 1,6266 1,6262
E: Consumo estimado Punta: 995 1058 1035 1073 1042 1040 1069 2 - 0 0,0000 0,0000 0,0000
Fuera Punta: 995 1075 1053 1044 1055 1057 1062 3 - 0 0,0000 0,0000 0,0000
31 1,6271 1,6266 1,6262
Factor de Potencia:
Concepto Punta Valle Resto
Tg. Fi.: 0,483 0,492 0,481
Total de energía activa: 359172KWh
Recargo:
Lecturas
Nº Medidor Concepto: Cte. Consumo Detalle de Facturación Importe:
Anterior: Actual:
241609298 Energia activa punta 87106 91379 18.000 76914 R Cargo Variable Pico Transp. Sin Subsidio 76914 kWh *1.6271$/kWh 125.143,00
241609298 Energia Reactiva Punta 42488 44552 18.000 37152 R Cargo Variable Valle Transp. Sin Subsidio 90954 kWh *1.6262$/kWh 147.905,03
241609298 Energia activa resto 200137 210765 18.000 191304 R Cargo Variable Resto Transp. Sin Subsidio 191304 kWh *1.6266$/kWh 311.168,77
241609298 Energia Reactiva Resto 94639 99752 18.000 92034 R Potencia Pico por Transporte 800kW *1459.756 $/kW 1.167.805,19
Potencia Fuera de Pico por Transporte 850kW *1188.210 $/kW 1.009.978,80
241609298 Energia activa valle 97454 102507 18.000 90954 R
Exceso de Potencia en Pico Transporte 269kW *2189.635 $/kW 589.011,74
241609298 Energia Reactiva Valle 47494 49979 18.000 44730 R
Exceso de Potencia Fuera de Pico Transporte 212kW *1782.316 $/kW 377.850,89
241609298 Potencia punta 578 594 1.800 1069 R Intereses cheque rechazado 20.102,99
241609298 Potencia resto 587 590 1.800 1062 R Ajuste de Interes por mora 5,84
241609298 Potencia valle 572 578 1.800 1040 R CTT - Art.49 Res MIySP 763/25 71.834,40
Subtotal Por Servicio Eléctrico sin Subsidio 3.820.806,65
SUBTOTAL POR SERVICIO ELECTRICO 3.820.806,65
IVA Responsable Inscripto - Ley Nac 23.349 27.00000% 1.031.617,80
Ley 11.769 Art. 74 0.00100% 38,21
Ley 11.769 Art. 75 6.00000% 229.248,40
Resolucion Gral. 3337/91 DGI 3.00000% 114.624,20
SUBTOTAL IMPUESTOS 1.375.528,61
Tasa de iluminacion municipal - La Plata 12.000,00
SUBTOTAL CARGOS VARIOS EXENTOS 12.000,00
Su gasto diario de electricidad es de $ 120285,92 Vencimientos Recargo
1º 10/01/2024 5.208.335,26
Próximo Vencimiento: 07/02/2024
I.V.A. del recargo: 29799,94 2º 15/01/2024 150.104,51 5.358.439,77
Página nº 1de 1
Remite Sucursal: CITY BELL
14 364 1896 CITY BELL - Tel.: 4722923
Período: 202312 Nº de factura:0020-01719216
Información Complementaria: Tarifa: T5M12 - Media Tension NIR: 0-3512065-01-01/01/2024
Esta factura incluye Subsidio Estado Nacional por $0 Vencimientos Recargo Importe:
1º 10/01/2024 5.208.335,26
2º 15/01/2024 150.104,51 5.358.439,77
No debe abonarse en banco.""".splitlines()

LINEAS_EDELAP_202402 = """FRANQUEO A PAGAR
LIQUIDACION DE SERVICIOS PUBLICOS CLASE A TRANSLYF SA
R.N.P.S.P. Nro. 180
202402 0020-01766800
Período Nº de Factura
EMPRESA DISTRIBUIDORA LA PLATA S.A.
COOP UNION PAPELERA PLATENSE LIMITADA
Diagonal 80 Nro 1001 I.V.A.: Responsable Inscripto
Titular del Suministro
Ing. Brutos: Exento Ag.Percepcion: 000-650839-6
514 s/n Cno Centenario 1901 RINGUELET
Remite Sucursal: CITY BELL
Domicilio Postal
14 364 1896 CITY BELL - Tel.: 4722923
CAMINO CENTENARIO s/n . Esq 515 Fondo a 12 / Union Papelera Platense
Ringu GONNET
NIR 0 3512065 01 01/03/2024 Domicilio del suministro
Condición Fiscal: Resp. inscripto CUIT:30707619089 Cond. Ing Br.: Contr. Exento
Indique el número resaltado del renglón superior al momento de
efectuar un reclamo ante nuestras oficinas comerciales
Nº CESP: 35099005105506 Vto.: 07/03/2024 CIIU: 210102
Tipo de tarifa:T5M12 - Media Tension Fecha de emisión: 01/03/2024 Fecha lect. ant.: 01/02/2024 Fecha lect. actual: 01/03/2024 Días: 29
Potencias Contratadas (KW): Punta: Fuera Punta: Transporte Punta: 800.000 Transporte Fuera Punta: 850.000
Consumos de energía (KWh): Excesos de potencias Pond. de cuadros tarif. por unidad:
202308 202309 202310 202311 202312 202401 202402 Punta F. de punta Potencia
Punta: 91836 77886 87048 72072 76914 80514 47826 Valor 0 0 Fecha Días Punta F. Punta
Resto: 217206 165690 191898 160092 191304 186750 103086 Fecha Exceso: 29991231 29991231 1 - 29 1630,3042 1188,2103
Valle: 103680 89982 94230 85320 90954 86346 51210 Fecha de recontratación: 29991231 29991231 2 3 - - 0 0 0 0 , , 0 0 0 0 0 0 0 0 0 0 , , 0 0 0 0 0 0 0 0
Total: 412722 333558 373176 317484 359172 353610 202122 29 1630,3042 1188,2103
Consumos de Potencia (KW):
Subsidio al Csmo Energía sin Sub.
Periodos
Descripción de Códigos: Fecha Días Punta Resto Valle Punta Resto Valle
202308 202309 202310 202311 202312 202401 202402
R: Consumo real 1 - 29 3,4217 3,3098 3,2457
E: Consumo estimado Punta: 1035 1073 1042 1040 1069 1046 508 2 - 0 0,0000 0,0000 0,0000
Fuera Punta: 1053 1044 1055 1057 1062 1073 529 3 - 0 0,0000 0,0000 0,0000
29 3,4217 3,3098 3,2457
Factor de Potencia:
Concepto Punta Valle Resto
Tg. Fi.: 0,196 0,191 0,195
Total de energía activa: 202122KWh
Recargo:
Lecturas
Nº Medidor Concepto: Cte. Consumo Detalle de Facturación Importe:
Anterior: Actual:
241609298 Energia activa punta 95852 98509 18.000 47826 R Cargo Variable Pico Transp. Sin Subsidio 47826 kWh *3.4217$/kWh 163.644,74
241609298 Energia activa punta 95852 95852 18.000 0 R Cargo Variable Valle Transp. Sin Subsidio 51210 kWh *3.2457$/kWh 166.209,99
241609298 Energia Reactiva Punta 46583 47104 18.000 9378 R Cargo Variable Resto Transp. Sin Subsidio 103086 kWh *3.3098$/kWh 341.197,75
241609298 Energia Reactiva Punta 46583 46583 18.000 0 R Potencia Pico por Transporte 800kW *1630.304 $/kW 1.304.243,38
Potencia Fuera de Pico por Transporte 850kW *1188.210 $/kW 1.009.978,80
241609298 Energia activa resto 221140 226867 18.000 103086 R
Ajuste de Interes por mora 132.493,29
241609298 Energia activa resto 221140 221140 18.000 0 R
CTT - Art.49 Res MIySP 763/25 40.424,40
241609298 Energia Reactiva Resto 104436 105554 18.000 20124 R
241609298 Energia Reactiva Resto 104436 104436 18.000 0 R
241609298 Energia activa valle 107304 110149 18.000 51210 R
241609298 Energia activa valle 107304 107304 18.000 0 R
241609298 Energia Reactiva Valle 52172 52716 18.000 9792 R
241609298 Energia Reactiva Valle 52172 52172 18.000 0 R
241609298 Potencia punta 0 282 1.800 508 R
241609298 Potencia punta 581 0 1.800 0 R
241609298 Potencia resto 0 294 1.800 529 R
241609298 Potencia resto 596 0 1.800 0 R
241609298 Potencia valle 0 287 1.800 517 R
241609298 Potencia valle 587 0 1.800 0 R
Subtotal Por Servicio Eléctrico sin Subsidio 3.158.192,35
SUBTOTAL POR SERVICIO ELECTRICO 3.158.192,35
IVA Responsable Inscripto - Ley Nac 23.349 27.00000% 852.711,93
Ley 11.769 Art. 74 0.00100% 31,58
Ley 11.769 Art. 75 6.00000% 189.491,54
Resolucion Gral. 3337/91 DGI 3.00000% 94.745,77
Su gasto diario de electricidad es de $ 102940,51 Vencimientos Recargo
1º ******** ********
Próximo Vencimiento: ********
I.V.A. del recargo: ******** 2º ******** ******** ********
Página nº 1de 2
Remite Sucursal: CITY BELL
14 364 1896 CITY BELL - Tel.: 4722923
Período: 202402 Nº de factura:0020-01766800
Información Complementaria: Tarifa: T5M12 - Media Tension NIR: 0-3512065-01-01/03/2024
Esta factura incluye Subsidio Estado Nacional por $0 Vencimientos Recargo Importe:
1º ******** ********
2º ******** ******** ********
No debe abonarse en banco.
FRANQUEO A PAGAR
LIQUIDACION DE SERVICIOS PUBLICOS CLASE A TRANSLYF SA
R.N.P.S.P. Nro. 180
202402 0020-01766800
Período Nº de Factura
EMPRESA DISTRIBUIDORA LA PLATA S.A.
COOP UNION PAPELERA PLATENSE LIMITADA
Diagonal 80 Nro 1001 I.V.A.: Responsable Inscripto
Titular del Suministro
Ing. Brutos: Exento Ag.Percepcion: 000-650839-6
514 s/n Cno Centenario 1901 RINGUELET
Remite Sucursal: CITY BELL
Domicilio Postal
14 364 1896 CITY BELL - Tel.: 4722923
CAMINO CENTENARIO s/n . Esq 515 Fondo a 12 / Union Papelera Platense
Ringu GONNET
NIR 0 3512065 01 01/03/2024 Domicilio del suministro
Condición Fiscal: Resp. inscripto CUIT:30707619089 Cond. Ing Br.: Contr. Exento
Indique el número resaltado del renglón superior al momento de
efectuar un reclamo ante nuestras oficinas comerciales
Nº CESP: 35099005105506 Vto.: 07/03/2024 CIIU: 210102
Tipo de tarifa:T5M12 - Media Tension Fecha de emisión: 01/03/2024 Fecha lect. ant.: 01/02/2024 Fecha lect. actual: 01/03/2024 Días: 29
Potencias Contratadas (KW): Punta: Fuera Punta: Transporte Punta: 800.000 Transporte Fuera Punta: 850.000
Consumos de energía (KWh): Excesos de potencias Pond. de cuadros tarif. por unidad:
202308 202309 202310 202311 202312 202401 202402 Punta F. de punta Potencia
Punta: 91836 77886 87048 72072 76914 80514 47826 Valor 0 0 Fecha Días Punta F. Punta
Resto: 217206 165690 191898 160092 191304 186750 103086 Fecha Exceso: 29991231 29991231 1 - 29 1630,3042 1188,2103
Valle: 103680 89982 94230 85320 90954 86346 51210 Fecha de recontratación: 29991231 29991231 2 3 - - 0 0 0 0 , , 0 0 0 0 0 0 0 0 0 0 , , 0 0 0 0 0 0 0 0
Total: 412722 333558 373176 317484 359172 353610 202122 29 1630,3042 1188,2103
Consumos de Potencia (KW):
Subsidio al Csmo Energía sin Sub.
Periodos
Descripción de Códigos: Fecha Días Punta Resto Valle Punta Resto Valle
202308 202309 202310 202311 202312 202401 202402
R: Consumo real 1 - 29 3,4217 3,3098 3,2457
E: Consumo estimado Punta: 1035 1073 1042 1040 1069 1046 508 2 - 0 0,0000 0,0000 0,0000
Fuera Punta: 1053 1044 1055 1057 1062 1073 529 3 - 0 0,0000 0,0000 0,0000
29 3,4217 3,3098 3,2457
Factor de Potencia:
Concepto Punta Valle Resto
Tg. Fi.: 0,196 0,191 0,195
Total de energía activa: 202122KWh
Recargo:
Lecturas
Nº Medidor Concepto: Cte. Consumo Detalle de Facturación Importe:
Anterior: Actual:
SUBTOTAL IMPUESTOS 1.136.980,82
Tasa de iluminacion municipal - La Plata 30.000,00
SUBTOTAL CARGOS VARIOS EXENTOS 30.000,00
Su gasto diario de electricidad es de $ 102940,51 Vencimientos Recargo
1º 11/03/2024 4.325.173,17
Próximo Vencimiento: 08/04/2024
I.V.A. del recargo: 29175,65 2º 18/03/2024 146.959,92 4.472.133,09
Página nº 2de 2
Remite Sucursal: CITY BELL
14 364 1896 CITY BELL - Tel.: 4722923
Período: 202402 Nº de factura:0020-01766800
Información Complementaria: Tarifa: T5M12 - Media Tension NIR: 0-3512065-01-01/03/2024
Esta factura incluye Subsidio Estado Nacional por $0 Vencimientos Recargo Importe:
1º 11/03/2024 4.325.173,17
2º 18/03/2024 146.959,92 4.472.133,09
No debe abonarse en banco.""".splitlines()


def _variante(lineas: list[str], viejo: str, nuevo: str | None) -> list[str]:
    """Deriva del fixture literal una variante que cambia (o quita, con `nuevo=None`) UN token
    puntual; el resto del texto sigue siendo el real, no se retipea."""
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
    Potencia punta 605 583 1.800 1049 R
    Potencia resto 605 800 1.000 800 R
    Potencia valle 605 750 1.000 750 R
    Nº de factura: 123456-1
    Tipo de tarifa: T3
    Días: 30
    Vencimientos Recargo
    1º 10/12/2024 21.031.736,78
    """

ENERGIA_SIMULADA = SimpleNamespace(
    total_kwh=150000.0,
    reactiva_punta_kvarh=12000.0,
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
