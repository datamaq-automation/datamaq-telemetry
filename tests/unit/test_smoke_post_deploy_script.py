"""tests/unit/test_smoke_post_deploy_script.py — Tests unitarios de scripts/smoke_post_deploy.py."""

import http.client
import io
import urllib.error
from unittest.mock import MagicMock, patch

from scripts.smoke_post_deploy import verificar_servicio


def _mock_response(status: int, body: bytes) -> MagicMock:
    resp = MagicMock()
    resp.status = status
    resp.read.return_value = body
    resp.__enter__.return_value = resp
    return resp


def test_sin_token_servicio_listo_con_payload_publico(monkeypatch):
    monkeypatch.delenv("OBSERVABILITY_TOKEN", raising=False)
    mock_resp = _mock_response(200, b'{"status": "ready", "version": "1.0.0"}')

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        ok = verificar_servicio("https://test.example.com/health/ready", max_intentos=1, espera_segundos=0)
        assert ok is True
        assert mock_urlopen.call_count == 1
        req = mock_urlopen.call_args[0][0]
        assert "X-observability-token" not in {k.title(): v for k, v in req.header_items()}


def test_sin_token_servicio_no_listo_503_y_not_ready(monkeypatch):
    monkeypatch.delenv("OBSERVABILITY_TOKEN", raising=False)
    err_503 = urllib.error.HTTPError(
        "https://test.example.com/health/ready",
        503,
        "Service Unavailable",
        http.client.HTTPMessage(),
        io.BytesIO(b'{"status": "not_ready", "version": "1.0.0"}'),
    )
    mock_not_ready = _mock_response(200, b'{"status": "not_ready", "version": "1.0.0"}')
    mock_db_false = _mock_response(200, b'{"status": "ready", "database_conectada": false}')

    with patch("urllib.request.urlopen", side_effect=[err_503, mock_not_ready, mock_db_false]) as mock_urlopen:
        ok = verificar_servicio("https://test.example.com/health/ready", max_intentos=3, espera_segundos=0)
        assert ok is False
        assert mock_urlopen.call_count == 3


def test_con_token_envia_header_y_servicio_listo(monkeypatch):
    monkeypatch.setenv("OBSERVABILITY_TOKEN", "obs-secreto-561")
    mock_resp = _mock_response(200, b'{"status": "ready", "database_conectada": true}')

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        ok = verificar_servicio("https://test.example.com/health/ready", max_intentos=1, espera_segundos=0)
        assert ok is True
        assert mock_urlopen.call_count == 1
        req = mock_urlopen.call_args[0][0]
        headers = dict(req.header_items())
        assert headers.get("X-observability-token") == "obs-secreto-561"


def test_con_token_servicio_no_listo_exige_database_conectada_true():
    mock_sin_db = _mock_response(200, b'{"status": "ready", "version": "1.0.0"}')
    mock_db_false = _mock_response(200, b'{"status": "ready", "database_conectada": false}')

    with patch("urllib.request.urlopen", side_effect=[mock_sin_db, mock_db_false]) as mock_urlopen:
        ok = verificar_servicio(
            "https://test.example.com/health/ready",
            max_intentos=2,
            espera_segundos=0,
            token_observabilidad="token-param",
        )
        assert ok is False
        assert mock_urlopen.call_count == 2


def test_verificar_servicio_reintenta_si_not_ready_y_luego_recupera(monkeypatch):
    monkeypatch.delenv("OBSERVABILITY_TOKEN", raising=False)
    mock_not_ready = _mock_response(200, b'{"status": "not_ready"}')
    mock_ready = _mock_response(200, b'{"status": "ready", "version": "1.0.0"}')

    with patch("urllib.request.urlopen", side_effect=[mock_not_ready, mock_ready]) as mock_urlopen:
        ok = verificar_servicio("https://test.example.com/health/ready", max_intentos=2, espera_segundos=0)
        assert ok is True
        assert mock_urlopen.call_count == 2


def test_verificar_servicio_falla_si_persiste_error(monkeypatch):
    monkeypatch.delenv("OBSERVABILITY_TOKEN", raising=False)
    err = urllib.error.URLError("Connection refused")
    with patch("urllib.request.urlopen", side_effect=err) as mock_urlopen:
        ok = verificar_servicio("https://test.example.com/health/ready", max_intentos=3, espera_segundos=0)
        assert ok is False
        assert mock_urlopen.call_count == 3
