"""Construye el texto final de la respuesta a partir de datos crudos.

- Camino KEYWORD: siempre usa estas plantillas.
- Camino LLM (ReAct): el modelo suele redactar al final; si no lo hace,
  el loop cae aqui con el ultimo resultado de tool.
"""
import json
from typing import Any

from agente.modelos import HerramientaLlm


def formatear_resultado_tool(nombre_herramienta: str, resultado_json: str) -> str:
    """Traduce el JSON crudo de una herramienta a una oracion en espanol."""
    try:
        datos = json.loads(resultado_json)
    except json.JSONDecodeError:
        return "No se pudo interpretar la respuesta de la herramienta."

    if isinstance(datos, dict) and "error" in datos:
        return f"No se pudo completar la consulta: {datos['error']}"

    if nombre_herramienta == "get_api_v1_usuarios":
        return _formatear_usuarios(datos)
    if nombre_herramienta == "get_api_v1_gestiones_escolares":
        return _formatear_gestiones(datos)
    if nombre_herramienta == "get_api_v1_gestiones_escolares_id_periodos":
        return _formatear_periodos(datos)
    if nombre_herramienta == "get_api_v1_profesores":
        return _formatear_profesores(datos)
    if nombre_herramienta == "get_api_v1_profesores_id_asignaciones":
        return _formatear_asignaciones_profesor(datos)
    if nombre_herramienta in ("get_api_v1_cursos", "get_api_v1_materias", "get_api_v1_estudiantes"):
        return _formatear_lista_paginada(datos, etiqueta="Registros")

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


def _formatear_gestiones(datos: Any) -> str:
    gestiones = _extraer_lista(datos)
    if not gestiones:
        return "No se encontraron gestiones escolares con ese criterio."

    partes = []
    for g in gestiones:
        nombre = g.get("nombre", "(sin nombre)")
        estado = g.get("estado", "?")
        gid = g.get("id", "")
        partes.append(f"{nombre} [{estado}] id={gid}")
    return "Gestiones escolares: " + "; ".join(partes)


def _formatear_periodos(datos: Any, solo_abiertos: bool = False) -> str:
    periodos = _extraer_lista(datos)
    if solo_abiertos:
        periodos = [p for p in periodos if str(p.get("estado", "")).upper() == "ABIERTO"]
    if not periodos:
        return "No se encontraron periodos" + (" abiertos" if solo_abiertos else "") + "."

    partes = []
    for p in periodos:
        nombre = p.get("nombre", "(sin nombre)")
        estado = p.get("estado", "?")
        inicio = p.get("fechaInicio", "?")
        fin = p.get("fechaFin", "?")
        partes.append(f"{nombre} ({estado}) {inicio} a {fin}")
    prefijo = "Periodos abiertos: " if solo_abiertos else "Periodos: "
    return prefijo + "; ".join(partes)


def _formatear_profesores(datos: Any) -> str:
    profesores = _extraer_lista(datos)
    if not profesores:
        return "No se encontraron profesores con ese criterio."
    partes = [
        f"{p.get('nombreCompleto', '(sin nombre)')} id={p.get('id', '')}"
        for p in profesores
    ]
    return "Profesores encontrados: " + ", ".join(partes)


def _formatear_asignaciones_profesor(datos: Any) -> str:
    asignaciones = _extraer_lista(datos)
    if not asignaciones:
        return "Ese profesor no tiene asignaciones de curso/materia."
    partes = []
    for a in asignaciones:
        materia = a.get("materiaNombre", "?")
        curso = a.get("cursoNombre", "?")
        paralelo = a.get("paraleloNombre", "?")
        partes.append(f"{materia} en {curso} paralelo {paralelo}")
    return "Asignaciones: " + "; ".join(partes)


def _formatear_lista_paginada(datos: Any, etiqueta: str) -> str:
    items = _extraer_lista(datos)
    if not items:
        return f"No se encontraron {etiqueta.lower()}."
    return f"{etiqueta} encontrados: {len(items)}. " + json.dumps(items, ensure_ascii=False)[:500]


def _extraer_lista(datos: Any) -> list[dict[str, Any]]:
    if isinstance(datos, list):
        return [x for x in datos if isinstance(x, dict)]
    if isinstance(datos, dict):
        content = datos.get("content")
        if isinstance(content, list):
            return [x for x in content if isinstance(x, dict)]
    return []


def mensaje_fuera_de_alcance(herramientas: list[HerramientaLlm]) -> str:
    """Mensaje de 'no se' cuando ninguna herramienta aplica."""
    if not herramientas:
        return "No puedo responder eso. Por ahora no tengo ninguna herramienta disponible."

    lineas = "\n".join(f"- {h.descripcion} ({h.metodo_http} {h.path})" for h in herramientas)
    return f"No puedo responder eso con la informacion disponible. Esto si puedo responder:\n{lineas}"
