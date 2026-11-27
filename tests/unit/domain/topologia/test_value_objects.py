"""tests/unit/domain/topologia/test_value_objects.py — Pruebas unitarias de Value Objects puros."""

import pytest

from src.domain.topologia.exceptions import (
    CoordenadasInvalidasError,
    CuitInvalidoError,
    EmailInvalidoError,
    TensionNominalInvalidaError,
)
from src.domain.topologia.value_objects import (
    CUIT,
    CoordenadasPlano2D,
    DimensionPlano2D,
    EmailContacto,
    TensionNominal,
)


class TestCUIT:
    """Verificación de invariantes tributarios argentinos (AFIP)."""

    def test_cuit_valido_con_guiones(self):
        # 30-71234567-8 no necesariamente da módulo 11 exacto, usemos CUITs matemáticamente válidos:
        # 20-12345678-3:
        # base: 2 0 1 2 3 4 5 6 7 8
        # mult: 5 4 3 2 7 6 5 4 3 2
        # prod: 10 + 0 + 3 + 4 + 21 + 24 + 25 + 24 + 21 + 16 = 148
        # 148 % 11 = 5 -> 11 - 5 = 6 (DV = 6) -> 20-12345678-6
        cuit = CUIT("20-12345678-6")
        assert cuit.valor == "20123456786"
        assert cuit.formateado == "20-12345678-6"
        assert str(cuit) == "20-12345678-6"

    def test_cuit_valido_sin_guiones(self):
        cuit = CUIT("20123456786")
        assert cuit.valor == "20123456786"
        assert cuit.formateado == "20-12345678-6"

    def test_cuit_cooperativa_valido(self):
        # Prefijo 30, base: 3070857948
        # 3 0 7 0 8 5 7 9 4 8
        # 5 4 3 2 7 6 5 4 3 2
        # 15 + 0 + 21 + 0 + 56 + 30 + 35 + 36 + 12 + 16 = 221
        # 221 % 11 = 1 -> DV = 9 -> 30-70857948-9
        cuit = CUIT("30-70857948-9")
        assert cuit.valor == "30708579489"

    def test_cuit_largo_invalido(self):
        with pytest.raises(CuitInvalidoError, match="exactamente 11 dígitos"):
            CUIT("20-12345678-99")

    def test_cuit_prefijo_invalido(self):
        with pytest.raises(CuitInvalidoError, match="Prefijo de CUIT '99' no reconocido"):
            CUIT("99123456781")

    def test_cuit_digito_verificador_invalido(self):
        with pytest.raises(CuitInvalidoError, match="Dígito verificador de CUIT inválido"):
            CUIT("20-12345678-5")  # El correcto es 6

    def test_cuit_es_inmutable(self):
        cuit = CUIT("20123456786")
        with pytest.raises(AttributeError):
            cuit.valor = "30708579489"  # type: ignore


class TestEmailContacto:
    """Verificación de formato de correo de contacto."""

    def test_email_valido(self):
        email = EmailContacto("  Info@Empresa.com.AR  ")
        assert email.valor == "info@empresa.com.ar"
        assert str(email) == "info@empresa.com.ar"

    @pytest.mark.parametrize("invalido", ["", "sin-arroba", "con espacio@dominio.com", "@dominio.com", "user@"])
    def test_email_invalido(self, invalido):
        with pytest.raises(EmailInvalidoError, match="Formato de correo electrónico inválido"):
            EmailContacto(invalido)


class TestCoordenadasYDimensiones:
    """Verificación de rangos porcentuales para planos 2D."""

    def test_coordenadas_validas(self):
        coord = CoordenadasPlano2D(25.5, 75.123456)
        assert coord.x == 25.5
        assert coord.y == 75.1235  # Redondeado a 4 decimales

    @pytest.mark.parametrize("x, y", [(-0.1, 50.0), (50.0, -0.1), (100.1, 50.0), (50.0, 105.0)])
    def test_coordenadas_fuera_de_rango(self, x, y):
        with pytest.raises(CoordenadasInvalidasError, match=r"\[0.0, 100.0\]%"):
            CoordenadasPlano2D(x, y)

    def test_dimension_valida(self):
        dim = DimensionPlano2D(10.0, 20.0)
        assert dim.ancho == 10.0
        assert dim.alto == 20.0

    @pytest.mark.parametrize("w, h", [(-1.0, 10.0), (10.0, -1.0), (100.5, 50.0)])
    def test_dimension_invalida(self, w, h):
        with pytest.raises(CoordenadasInvalidasError, match=r"\[0.0, 100.0\]%"):
            DimensionPlano2D(w, h)


class TestTensionNominal:
    """Verificación de magnitudes eléctricas de tensión IEC 60038."""

    def test_baja_tension(self):
        t = TensionNominal(380.0)
        assert t.voltios == 380.0
        assert t.es_baja_tension is True
        assert t.es_media_tension is False
        assert str(t) == "380 V"

    def test_media_tension(self):
        t = TensionNominal(13200.0)
        assert t.voltios == 13200.0
        assert t.es_baja_tension is False
        assert t.es_media_tension is True
        assert str(t) == "13.2 kV"

    @pytest.mark.parametrize("v", [0.0, -220.0, -1.0])
    def test_tension_invalida(self, v):
        with pytest.raises(TensionNominalInvalidaError, match="estrictamente positiva"):
            TensionNominal(v)
