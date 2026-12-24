# Históricos: retención, series y calidad del dato

Los parámetros y encabezados de cada ruta están en
[`frontend-integration-guide.md`](frontend-integration-guide.md) §4. Acá está el porqué.

## Cuánto se guarda y cuánto se ve

- La ingesta guarda una lectura instantánea por medidor cada 300 s. En ráfaga llegan más, pero las intermedias solo se
  muestran en vivo.
- **Lo que se ve** depende del plan (`politicas_suscripcion.py`): con PRO vigente, 365 días y sin intervalo mínimo; sin
  PRO, 7 días y puntos de 1 hora. El corte real viaja en `X-Datos-Desde`. En un nodo es el corte más reciente de sus
  medidores, para que la suma nunca quede incompleta sin aviso.
- **Lo que se conserva** (piso de `POST /api/v1/system/purge`): 45 días de lecturas, 5 años de energía, 7 días de
  registros de estado y 30 días de alertas resueltas. La ruta simula salvo `confirmar`.
- `scripts/purge_telemetry.py` **no** aplica ese piso. Admite `--hasta "AAAA-MM-DD HH:MM:SS"` (UTC); una fecha futura se
  rechaza.

## Escala fija del gráfico de potencia

`X-Potencia-Referencia-W` es el percentil 99 de los últimos 30 días, sobre la misma serie que dibuja el gráfico
(`potencia_referencia.py`). En un nodo se calcula sobre la suma, no se suman percentiles: los picos no son simultáneos.
Se omite con menos de 24 horas con datos, para que un equipo recién instalado no fije la escala. Se guarda 15 minutos en
memoria.

Costo conocido: al vencer la caché se leen y agregan las lecturas crudas (unas 2.000 en 7 días tardaron cerca de 1 s).
Para 30 días con PRO conviene agregar en SQL. Al hacerlo: `AVG` no reproduce la suma de fases cuando falta el total, y
`UNIX_TIMESTAMP` usa la zona de la sesión de MySQL, no UTC.

## Suma entre medidores

Primero se promedia cada medidor dentro del intervalo y después se suman los promedios. Sumar todas las lecturas
multiplica la potencia cuando un medidor está en ráfaga: así apareció un pico falso de decenas de veces el real. Vale
también para `tools/mcp/server.py`, que tiene su propia agregación.

## Energía por día o mes

- El consumo de un período es el último acumulado menos el último del período anterior, en la zona pedida. El primer
  período no tiene referencia y vale `null`.
- `periodos_sin_datos_previos` dice cuántos períodos completos sin datos absorbió ese valor. Con más de 0, la barra
  incluye consumo de días anteriores. Un corte que no llega a cubrir un período entero no se detecta.

## Instalaciones monofásicas y fases sin transformador

`1P2W`, o una sola fase en `fases_con_ti`, es monofásica. No tiene tensión de línea, desbalance ni neutro: esos cuatro
campos valen `null` y no se generan alertas de desbalance. En cualquier instalación, una fase sin TI conserva la
tensión y su THD de tensión; corriente, potencias, FP y THD de corriente valen `null`, porque lo que mide el equipo ahí
es ruido.

## Distorsión armónica (THD)

- Llega por `…/harmonics` y se guarda en la última lectura persistida dentro de `granularidad + 60 s` (360 s). Si no hay
  ninguna, se descarta y queda en el log: `harmonics_sin_fila_en_ventana` o `harmonics_sin_thd_valido`.
- `thd_i_fiable` es `true` solo si la corriente supera el 10 % de la nominal del TI declarada. Sin esa nominal vale
  `null`. El umbral es interno, no normativo. La corriente puede ser de hasta 6 minutos antes que el THD.
- El THD de corriente del balance de energía se recibe como parámetro: no sale de las lecturas.
