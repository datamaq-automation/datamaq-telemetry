"""src/infrastructure/auth/totp_service.py."""

import hmac
import io
from datetime import datetime

import pyotp
import qrcode
import qrcode.image.svg
from pyotp.totp import TOTP

from src.domain.auth.ports import ServicioTOTPPort


class PyOtpService(ServicioTOTPPort):
    def generar_secreto(self) -> str:
        return pyotp.random_base32()

    def verificar_codigo_con_ventana(
        self, secreto: str, codigo: str, ventana_valida: int = 1
    ) -> tuple[bool, int | None]:
        codigo_limpio = codigo.strip().replace(" ", "").replace("-", "")
        if not codigo_limpio:
            return False, None
        try:
            totp = TOTP(secreto)
            ahora = datetime.now()
            timecode_actual = totp.timecode(ahora)
            for i in range(-ventana_valida, ventana_valida + 1):
                tc = timecode_actual + i
                if hmac.compare_digest(codigo_limpio, str(totp.generate_otp(tc))):
                    return True, tc
            return False, None
        except Exception:
            return False, None

    def verificar_codigo(self, secreto: str, codigo: str) -> bool:
        valido, _ = self.verificar_codigo_con_ventana(secreto, codigo, ventana_valida=1)
        return valido

    def generar_uri(self, usuario: str, secreto: str, emisor: str = "DataMaq") -> str:
        totp = TOTP(secreto)
        return totp.provisioning_uri(name=usuario, issuer_name=emisor)

    def generar_qr_svg(self, uri: str) -> str:
        factory = qrcode.image.svg.SvgPathImage
        img = qrcode.make(uri, image_factory=factory)
        stream = io.BytesIO()
        img.save(stream)
        return stream.getvalue().decode("utf-8")
