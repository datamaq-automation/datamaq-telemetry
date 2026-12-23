"""tests/unit/test_email_sanitizacion.py — Verifica sanitización HTML en templates de correo."""

from datetime import datetime, timezone

from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo
from src.domain.telemetria.value_objects import MacAddress, SeveridadAlerta
from src.infrastructure.auth.email_service import (
    SmtpEmailService,
    _construir_mensaje_alerta_critica,
)


def test_email_recuperacion_escapa_enlace_malicioso():
    servicio = SmtpEmailService(app_env="production")
    enlace_malicioso = 'https://app.datamaq.com.ar/reset?token=abc"><script>alert(1)</script>'

    # Capturar mensaje llamando a enviar_email_recuperacion interceptando _enviar_smtp
    mensajes_enviados = []
    servicio._enviar_smtp = lambda msg, ev, dest: mensajes_enviados.append(msg) or True

    servicio.enviar_email_recuperacion("user@datamaq.com.ar", enlace_malicioso)
    assert len(mensajes_enviados) == 1
    msg = mensajes_enviados[0]

    # El payload HTML debe tener el enlace escapado y no el script sin escapar
    payload_html = ""
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            payload_html = part.get_content()

    assert "<script>" not in payload_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in payload_html


def test_email_alerta_critica_escapa_campos_dinamicos():
    dispositivo = Dispositivo(
        id="dev-1",
        device_uid=MacAddress("00:11:22:33:44:55"),
        nombre="Medidor <b>Inyectado</b> <img onerror='alert(1)'>",
    )
    alerta = AlertaDispositivo(
        id=1,
        dispositivo_id="dev-1",
        tipo_alerta="Sobretensión <u>Fase R</u>",
        severidad=SeveridadAlerta.CRITICAL,
        mensaje="Tensión 255V <script>evil()</script>",
        disparada_en=datetime.now(timezone.utc),
        valor_medido=255.4,
        valor_umbral=240.0,
        unidad="V <img src=x>",
        fase="R <script>",
    )

    msg = _construir_mensaje_alerta_critica(
        alerta=alerta,
        dispositivo=dispositivo,
        destinatarios=["admin@datamaq.com.ar"],
        from_email="no-reply@datamaq.com.ar",
        app_url="https://app-dev.example",
    )

    payload_html = ""
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            payload_html = part.get_content()

    assert "<script>" not in payload_html
    assert "<img onerror" not in payload_html
    assert "<b>" not in payload_html
    assert "&lt;b&gt;Inyectado&lt;/b&gt;" in payload_html
    assert "&lt;script&gt;evil()&lt;/script&gt;" in payload_html
