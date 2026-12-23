"""src/domain/telemetria/textos_alerta.py — Lo que el cliente puede leer de una alarma (#327).

Seguridad eléctrica: abrir el secundario de un TI con carga genera tensiones peligrosas. Ningún texto puede pedirle al
cliente una acción en el tablero. Las indicaciones técnicas están en docs/deteccion-anomalias-fases-y-polaridad.md.
"""

import re

SI_SE_REPITE = "Si se repite, avisanos."
NO_ABRAS_EL_TABLERO = "No abras el tablero: eso lo hace solo personal electricista habilitado."
# La app muestra las observaciones solo con la alarma resuelta: el aviso va en el mensaje.
AVISO_TABLERO = f"{SI_SE_REPITE} {NO_ABRAS_EL_TABLERO}"

# Frases de las alarmas guardadas antes de #327. No se reescribe la base: se cambian al mostrarlas.
_FRASES_RETIRADAS = tuple(
    (re.compile(patron), reemplazo)
    for patron, reemplazo in (
        (r"Verificar polaridad del TI o rotacion angular de correccion\.?", AVISO_TABLERO),
        (
            r"Verificar el sentido de la flecha física o invertir la polaridad por software en 192\.168\.4\.1\.?",
            AVISO_TABLERO,
        ),
        (r"Circuito secundario abierto o TI no abrazando el conductor\.?", AVISO_TABLERO),
        (r"Si medidor no tiene generacion, verificar: 1\) .* 3\) Cableado de tension vs\. TI mismo\.", SI_SE_REPITE),
        (r"Corregir conexionado en campo: desconectar o reubicar el TI secundario a su .*\.", SI_SE_REPITE),
        (r"Verificar cableado de bornera y conexión del núcleo toroidal en Fase [RST]\.", SI_SE_REPITE),
        (r"Verificar secuencia y conexión de bornes de tensión o rotar canales de TI\.", SI_SE_REPITE),
        (r"Verificar que el canal de corriente y tension correspondan a la misma fase fisica\.", SI_SE_REPITE),
        (r"Invertir dos fases en el tablero principal de alimentacion\.", NO_ABRAS_EL_TABLERO),
        (r" Redistribuir cargas monofasicas entre las tres fases\.", ""),
        (r" Evaluar balanceo de lineas\.", ""),
        (r" Desconectar escalones fijos\.", ""),
        (r" Verificar presencia de cargas no lineales o variadores de velocidad\.", ""),
    )
)


def para_el_cliente(texto: str) -> str:
    """Solo cambia esas frases: lo que escribió una persona al resolver la alarma queda igual."""
    for patron, reemplazo in _FRASES_RETIRADAS:
        texto = patron.sub(reemplazo, texto)
    return texto


def sin_aviso(mensaje: str) -> str:
    """El mensaje sin el aviso final, para armar textos que juntan varias alarmas."""
    return mensaje.removesuffix(f" {AVISO_TABLERO}")
