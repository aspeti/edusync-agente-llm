"""Construye el texto final de la respuesta a partir de datos crudos.

Regla central de la tarea: la respuesta SIEMPRE la produce el codigo (estas
plantillas), nunca el modelo. El LLM, cuando se usa, solo decide que
herramienta llamar (camino LLM); nunca redacta el texto que ve el usuario.
"""
import json
from typing import Any

from agente.modelos import HerramientaLlm


def formatear_resultado_tool(nombre_herramienta: str, resultado_json: str) -> str:
    """Traduce el JSON crudo devuelto por una herramienta a una oracion en espanol.

    Cada herramienta tiene su propia plantilla porque la forma de los datos
    es distinta. Si la herramienta no tiene una plantilla especifica, se
    devuelve el JSON tal cual (nunca se le pide al LLM que lo redacte).
    """
    try:
        datos = json.loads(resultado_json)
    except json.JSONDecodeError:
        return "No se pudo interpretar la respuesta de la herramienta."

    if isinstance(datos, dict) and "error" in datos:
        return f"No se pudo completar la consulta: {datos['error']}"

    if nombre_herramienta == "get_api_v1_usuarios":
        return _formatear_usuarios(datos)

    return json.dumps(datos, ensure_ascii=False)


def _formatear_usuarios(datos: dict[str, Any]) -> str:
    usuarios = datos.get("content", []) if isinstance(datos, dict) else []
    if not usuarios:
        return "No se encontraron usuarios que cumplan ese criterio."

    partes = [
        f"{usuario.get('nombreCompleto', '(sin nombre)')} ({usuario.get('email', 'sin email')})"
        for usuario in usuarios
    ]
    return "Usuarios encontrados: " + ", ".join(partes)


def mensaje_fuera_de_alcance(herramientas: list[HerramientaLlm]) -> str:
    """Mensaje de "no se" cuando ninguna herramienta (ni el catalogo, ni el LLM) aplica.

    Nunca inventa una respuesta: en cambio, enumera que herramientas si tiene
    disponibles, para que el usuario sepa que puede preguntar.
    """
    if not herramientas:
        return "No puedo responder eso. Por ahora no tengo ninguna herramienta disponible."

    lineas = "\n".join(f"- {h.descripcion} ({h.metodo_http} {h.path})" for h in herramientas)
    return f"No puedo responder eso con la informacion disponible. Esto si puedo responder:\n{lineas}"
