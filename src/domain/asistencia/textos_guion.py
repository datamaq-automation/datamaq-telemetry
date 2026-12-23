"""src/domain/asistencia/textos_guion.py — Todo lo que dice el asistente automático (#325).

Los aprueba el dueño. Ninguno puede llevar a abrir un tablero ni prometer un plazo de respuesta.
"""

from src.domain.asistencia.value_objects import MotivoAsistencia
from src.domain.telemetria.textos_alerta import NO_ABRAS_EL_TABLERO

SALUDO = "Hola. Soy el asistente automático de DataMaq. ¿En qué te ayudo?"
PREGUNTA_MOTIVO = "¿Sobre qué es?"
MOTIVOS: dict[MotivoAsistencia, str] = {
    MotivoAsistencia.SIN_DATOS: "No llegan datos",
    MotivoAsistencia.MEDICION_DUDOSA: "Una medición parece incorrecta",
    MotivoAsistencia.ALARMA: "Tengo una alarma",
    MotivoAsistencia.USO_DE_LA_APP: "Cómo usar la app",
    MotivoAsistencia.OTRO: "Otra cosa",
}
PREGUNTA_DETALLE = "Contame qué necesitás y se lo paso a DataMaq."

PREGUNTA_PLANTA = "¿En qué planta?"
PREGUNTA_PLANTA_POR_NOMBRE = "¿En qué planta? Escribí parte del nombre."
CONFIRMAR_EQUIPO = "¿Es por {equipo}?"
PREGUNTA_EQUIPO = "¿Qué equipo es?"
PREGUNTA_EQUIPO_POR_NOMBRE = "¿Qué equipo es? Escribí parte del nombre."
VARIAS_COINCIDENCIAS = "Encontré estos. ¿Cuál es?"

INTRO_RESULTADO = "Esto es lo que veo ahora:"
MAS_HALLAZGOS = "Y {cantidad} más."
SUGERENCIAS: dict[MotivoAsistencia, str] = {
    MotivoAsistencia.SIN_DATOS: (
        "Fijate si hubo un corte de luz o si se cayó internet en la planta. "
        "No abras el tablero: eso lo hace solo personal electricista habilitado."
    ),
    MotivoAsistencia.MEDICION_DUDOSA: (
        "Desde acá no puedo saber si esos valores son correctos. Si tenés otra medición de la misma hora, contánosla. "
        "No abras el tablero para medir: eso lo hace solo personal electricista habilitado."
    ),
    MotivoAsistencia.ALARMA: NO_ABRAS_EL_TABLERO,
}
PREGUNTA_RESULTADO = "¿Te alcanza con esto o preferís hablar con una persona?"

OPCION_PERSONA = "Hablar con una persona"
OPCION_SI = "Sí"
OPCION_OTRO_EQUIPO = "No, es otro"
OPCION_NO_SE_EQUIPO = "Otro o no sé cuál"
OPCION_ME_ALCANZA = "Con esto me alcanza"

ANOTADO = "Lo anoté."
SIN_COINCIDENCIAS = "No encontré ninguno con ese nombre."
OPCION_VENCIDA = "Esa opción ya no está disponible."

PASE = (
    "Le paso tu pedido a DataMaq. Si querés, sumá detalles acá: los van a leer. "
    "Las personas de tu planta con acceso a la app también van a ver esta conversación."
)
CIERRE = "Listo. Si necesitás algo más, escribime de nuevo."
SIN_PLANTAS = "Todavía no tenés ninguna planta asignada. Pedile el acceso a quien administra la app en tu empresa."
LIMITE_DE_PEDIDOS = (
    "Ya mandaste varios pedidos en la última hora. Podés seguir escribiendo en los que están abiertos. Si es urgente, "
    "usá la opción «Soporte Técnico WhatsApp» del menú: te contesta una persona del equipo de DataMaq."
)

DESCRIPCION_SIN_DETALLE = "Pedido hecho con el asistente automático, sin más detalles."
