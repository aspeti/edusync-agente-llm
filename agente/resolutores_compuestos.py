"""Resolutores compuestos en codigo (sin LLM) para consultas multipaso fiables.

Cuando el OpenAPI no ofrece un endpoint filtrado (ej. estudiantes de un
curso/paralelo), el LLM tiende a alucinar. Estos resolutores hacen la
cadena HTTP y filtran en Python.
"""
import logging
import re
from typing import Any

from agente.cliente_edusync import ClienteEduSync
from agente.modelos import RespuestaAgente

logger = logging.getLogger(__name__)

# "estudiantes del curso 1ro de Secundaria A" / "lista de estudiantes del curso X paralelo B"
_PATRON_ESTUDIANTES_CURSO = re.compile(
    r"estudiantes?.{0,40}?curso\s+(.+?)(?:\s+paralelo)?\s+([A-Za-z0-9])\s*$",
    re.IGNORECASE,
)


def _extraer_lista(datos: Any) -> list[dict[str, Any]]:
    if isinstance(datos, list):
        return [x for x in datos if isinstance(x, dict)]
    if isinstance(datos, dict):
        content = datos.get("content")
        if isinstance(content, list):
            return [x for x in content if isinstance(x, dict)]
    return []


def detectar_estudiantes_por_curso_paralelo(pregunta: str) -> tuple[str, str] | None:
    """Si la pregunta pide estudiantes de un curso+paralelo, devuelve (nombre_curso, paralelo)."""
    texto = " ".join(pregunta.strip().split())
    match = _PATRON_ESTUDIANTES_CURSO.search(texto)
    if not match:
        return None
    nombre_curso = match.group(1).strip(" .,;:")
    paralelo = match.group(2).upper()
    if not nombre_curso:
        return None
    return nombre_curso, paralelo


async def resolver_estudiantes_por_curso_paralelo(
    cliente: ClienteEduSync, nombre_curso: str, paralelo: str
) -> RespuestaAgente:
    """Cadena: cursos -> paralelos -> estudiantes -> inscripciones (filtro en codigo)."""
    fuentes: list[str] = []
    herramientas: list[str] = []

    cursos_raw = await cliente.llamar_endpoint("GET", "/api/v1/cursos", params={"q": nombre_curso, "size": 20})
    herramientas.append("get_api_v1_cursos")
    fuentes.append("GET /api/v1/cursos")
    cursos = _extraer_lista(cursos_raw)
    if not cursos:
        return RespuestaAgente(
            respuesta=f"No se encontro un curso que coincida con '{nombre_curso}'.",
            herramientas_usadas=herramientas,
            turnos=0,
            camino="KEYWORD",
            fuente=" -> ".join(fuentes),
        )

    curso = _mejor_curso(cursos, nombre_curso)
    curso_id = curso["id"]
    curso_nombre = curso.get("nombre", nombre_curso)

    paralelos_raw = await cliente.llamar_endpoint("GET", f"/api/v1/cursos/{curso_id}/paralelos")
    herramientas.append("get_api_v1_cursos_id_paralelos")
    fuentes.append("GET /api/v1/cursos/{id}/paralelos")
    paralelos = _extraer_lista(paralelos_raw)
    paralelo_obj = next((p for p in paralelos if str(p.get("nombre", "")).upper() == paralelo), None)
    if paralelo_obj is None:
        nombres = ", ".join(str(p.get("nombre")) for p in paralelos) or "(ninguno)"
        return RespuestaAgente(
            respuesta=(
                f"El curso '{curso_nombre}' no tiene paralelo '{paralelo}'. "
                f"Paralelos disponibles: {nombres}."
            ),
            herramientas_usadas=herramientas,
            turnos=0,
            camino="KEYWORD",
            fuente=" -> ".join(fuentes),
        )

    paralelo_id = paralelo_obj["id"]

    estudiantes_raw = await cliente.llamar_endpoint("GET", "/api/v1/estudiantes", params={"size": 100})
    herramientas.append("get_api_v1_estudiantes")
    fuentes.append("GET /api/v1/estudiantes")
    estudiantes = _extraer_lista(estudiantes_raw)

    coincidentes: list[dict[str, Any]] = []
    for estudiante in estudiantes:
        eid = estudiante.get("id")
        if not eid:
            continue
        inscripciones = await cliente.llamar_endpoint("GET", f"/api/v1/estudiantes/{eid}/inscripciones")
        herramientas.append("get_api_v1_estudiantes_id_inscripciones")
        if "GET /api/v1/estudiantes/{id}/inscripciones" not in fuentes:
            fuentes.append("GET /api/v1/estudiantes/{id}/inscripciones")
        for insc in _extraer_lista(inscripciones):
            if insc.get("cursoId") == curso_id and insc.get("paraleloId") == paralelo_id:
                coincidentes.append(estudiante)
                break

    if not coincidentes:
        texto = f"No hay estudiantes inscritos en {curso_nombre} paralelo {paralelo}."
    else:
        nombres = ", ".join(e.get("nombreCompleto", "(sin nombre)") for e in coincidentes)
        texto = (
            f"Estudiantes en {curso_nombre} paralelo {paralelo} "
            f"({len(coincidentes)}): {nombres}."
        )

    logger.info(
        "Resolutor compuesto estudiantes curso=%s paralelo=%s -> %d",
        curso_nombre,
        paralelo,
        len(coincidentes),
    )
    return RespuestaAgente(
        respuesta=texto,
        herramientas_usadas=herramientas,
        turnos=0,
        camino="KEYWORD",
        fuente=" -> ".join(fuentes),
    )


def _mejor_curso(cursos: list[dict[str, Any]], nombre_buscado: str) -> dict[str, Any]:
    """Prefiere coincidencia exacta (case-insensitive); si no, el primero del listado."""
    buscado = nombre_buscado.casefold()
    for curso in cursos:
        if str(curso.get("nombre", "")).casefold() == buscado:
            return curso
    for curso in cursos:
        if buscado in str(curso.get("nombre", "")).casefold():
            return curso
    return cursos[0]
