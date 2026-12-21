"""src/infrastructure/pdf/generador_reporte_iso50001.py — Generador PDF determinista sin dependencias externas (#344)."""

import unicodedata

from src.application.dtos.reporte_ejecutivo_sge_dto import ReporteEjecutivoIso50001DTO


def _normalizar_texto_pdf(texto: str) -> str:
    """Normaliza a ASCII seguro para fuentes estándar Type1 Helvetica y escapa paréntesis PDF."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))
    ascii_limpio = sin_tildes.encode("ascii", errors="replace").decode("ascii")
    return ascii_limpio.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _construir_lineas_reporte(reporte: ReporteEjecutivoIso50001DTO) -> list[tuple[bool, str]]:
    """Devuelve lista de (es_titulo, linea) para renderizar en el documento PDF."""
    lineas: list[tuple[bool, str]] = [
        (True, f"REPORTE EJECUTIVO {reporte.norma}"),
        (False, f"Planta: {reporte.planta_nombre} ({reporte.planta_id})"),
        (False, f"Generado en: {reporte.generado_en}"),
        (
            False,
            f"Contexto tarifario: {reporte.detalle_tarifa or 'Distribuidora: no declarada | Tarifa: no declarada'}",
        ),
        (False, ""),
        (True, "1. LINEAS DE BASE ENERGETICA (EnB / EnPI)"),
    ]
    if reporte.enpi_tipo is not None:
        val_enpi = f"{reporte.enpi_valor:.4f} {reporte.enpi_unidad}" if reporte.enpi_valor is not None else "sin datos"
        lineas.append((False, f"  EnPI ({reporte.enpi_tipo}): {val_enpi}"))
    for hueco in reporte.huecos[:5]:
        lineas.append((False, f"  [HUECO] {hueco[:95]}"))
    if not reporte.lineas_base:
        lineas.append((False, "  Sin lineas de base congeladas registradas."))
    else:
        for lb in reporte.lineas_base[:6]:
            lineas.append(
                (
                    False,
                    f"  - {lb.nombre} [{lb.nodo_nombre}] | SEC ref: {lb.sec_referencia_kwh_unidad:.3f} kWh/u | Base: {lb.potencia_base_kw:.1f} kW",
                )
            )

    lineas.extend([(False, ""), (True, "2. EVOLUCION DE AHORROS Y CUSUM")])
    if reporte.ahorros_cusum is None:
        lineas.append((False, "  Sin evaluacion CUSUM disponible (sin EnB activa)."))
    else:
        c = reporte.ahorros_cusum
        if c.ahorro_total_kwh is None or c.ahorro_porcentual is None or c.es_mejora is None:
            lineas.append(
                (
                    False,
                    f"  EnB: {c.linea_base_nombre} | Ahorro total: sin datos suficientes | Estado: SIN DATOS",
                )
            )
        else:
            estado_mejora = "MEJORA" if c.es_mejora else "DESVIO"
            lineas.append(
                (
                    False,
                    f"  EnB: {c.linea_base_nombre} | Ahorro total: {c.ahorro_total_kwh:.2f} kWh ({c.ahorro_porcentual:.2f}%) | Estado: {estado_mejora}",
                )
            )
        lineas.append((False, f"  Detalle: {c.detalle[:95]}"))

    pa = reporte.planes_accion
    lineas.extend(
        [
            (False, ""),
            (True, "3. PLANES DE ACCION ENERGETICOS (CICLO PDCA)"),
            (
                False,
                f"  Total: {pa.total} | Propuestos: {pa.propuestos} | En ejecucion: {pa.en_ejecucion} | Verificados: {pa.verificados}",
            ),
            (
                False,
                f"  Meta ahorro acumulada: {pa.meta_ahorro_total_kwh:.2f} kWh | Ahorro verificado: {pa.ahorro_verificado_total_kwh:.2f} kWh",
            ),
        ]
    )
    for p in pa.planes[:10]:
        verif = f"{p.ahorro_verificado_kwh:.1f}" if p.ahorro_verificado_kwh is not None else "-"
        lineas.append(
            (
                False,
                f"  - [{p.estado}] {p.titulo[:42]} | Meta: {p.meta_ahorro_kwh:.1f} kWh | Verif: {verif} kWh | Resp: {p.responsable[:20]}",
            )
        )
    return lineas


def generar_pdf_reporte_iso50001(reporte: ReporteEjecutivoIso50001DTO) -> bytes:
    """Genera un documento PDF 1.4 válido y determinista con el resumen ejecutivo ISO 50001."""
    lineas = _construir_lineas_reporte(reporte)
    comandos: list[str] = ["BT"]
    y = 795
    for es_titulo, texto in lineas:
        if y < 45:
            break
        fuente = "/F2" if es_titulo else "/F1"
        tamano = 12 if es_titulo else 9
        seguro = _normalizar_texto_pdf(texto)
        comandos.append(f"{fuente} {tamano} Tf 1 0 0 1 42 {y} Tm ({seguro}) Tj")
        y -= 18 if es_titulo else 14
    comandos.append("ET")
    stream_bytes = "\n".join(comandos).encode("latin-1")

    objetos: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
        f"6 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
        + stream_bytes
        + b"\nendstream\nendobj\n",
    ]

    salida = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objetos:
        offsets.append(len(salida))
        salida.extend(obj)

    xref_pos = len(salida)
    salida.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        salida.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    salida.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(salida)
