"""src/infrastructure/pdf/generador_acta_sgc.py — Generador PDF 1.4 determinista para actas SGC (#336)."""

from __future__ import annotations

import unicodedata

from src.domain.sgc.acta_homologacion import ActaHomologacionCertificada


def _normalizar_texto_pdf(texto: str) -> str:
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))
    ascii_limpio = sin_tildes.encode("ascii", errors="replace").decode("ascii")
    return ascii_limpio.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _construir_lineas_acta(acta: ActaHomologacionCertificada) -> list[tuple[bool, str]]:
    payload = acta.payload_canonico
    cal = payload.get("calibracion_ti")
    checklist = payload.get("checklist") or []
    ncs = payload.get("no_conformidades") or []

    lineas: list[tuple[bool, str]] = [
        (True, "ACTA DE HOMOLOGACION SGC - ISO 9001:2015"),
        (False, f"Puesta en servicio: {acta.puesta_id} | OT: {acta.orden_trabajo_id} | Estado: {acta.estado.value}"),
        (False, f"Planta: {acta.planta_id} | Dispositivo: {acta.dispositivo_id} | Responsable: {acta.responsable}"),
        (False, f"Emitida en: {payload.get('emitida_en', '')}"),
        (False, ""),
        (True, "1. CALIBRACION DE TRANSFORMADORES DE INTENSIDAD (TI)"),
    ]
    if isinstance(cal, dict):
        lineas.append(
            (
                False,
                f"  ct_ratio: {cal.get('ct_ratio')} | Orden fases: {cal.get('orden_fases')} | Invertidas: {cal.get('ct_fases_invertidas')}",
            )
        )
        lineas.append((False, f"  Series sensores: {cal.get('numeros_serie_sensores')}"))
    else:
        lineas.append((False, "  Sin calibracion TI adjunta."))

    lineas.extend([(False, ""), (True, f"2. CHECKLIST DE VERIFICACION ({len(checklist)} items)")])
    for item in checklist[:8]:
        marca = "OK" if item.get("verificado") else "PEND"
        lineas.append((False, f"  - [{marca}] {item.get('codigo')}: {str(item.get('descripcion', ''))[:68]}"))

    lineas.extend([(False, ""), (True, f"3. NO CONFORMIDADES REGISTRADAS ({len(ncs)})")])
    if not ncs:
        lineas.append((False, "  Sin no conformidades registradas."))
    else:
        for nc in ncs[:6]:
            est = "RESUELTA" if nc.get("resuelta") else "ABIERTA"
            lineas.append((False, f"  - [{est}] {nc.get('codigo')}: {str(nc.get('descripcion', ''))[:65]}"))

    lineas.extend(
        [
            (False, ""),
            (True, "4. FIRMA DIGITAL E INTEGRIDAD (SHA-256)"),
            (False, f"  SHA-256: {acta.sha256_acta}"),
        ]
    )
    return lineas


def generar_pdf_acta_homologacion(acta: ActaHomologacionCertificada) -> bytes:
    """Genera un PDF 1.4 válido y determinista con la firma SHA-256 del acta SGC."""
    lineas = _construir_lineas_acta(acta)
    comandos: list[str] = ["BT"]
    y = 795
    for es_titulo, texto in lineas:
        if y < 45:
            break
        fuente = "/F2" if es_titulo else "/F1"
        tamano = 11 if es_titulo else 9
        seguro = _normalizar_texto_pdf(texto)
        comandos.append(f"{fuente} {tamano} Tf 1 0 0 1 42 {y} Tm ({seguro}) Tj")
        y -= 17 if es_titulo else 13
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
    salida.extend(f"xref\n0 {len(objetos) + 1}\n".encode("ascii"))
    salida.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        salida.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    salida.extend(
        f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(salida)
