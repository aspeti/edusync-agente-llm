"""Catalogo de palabras clave alineado a las tools descubiertas desde EduSync.

Solo entradas de LISTADO (sin path {id}): si hace falta un UUID previo
(asignaciones, periodos, paralelos, etc.), el camino KEYWORD no aplica y
el agente escala a ReAct (LLM).

Tools cubiertas (nombres = DescubridorTools):
  get_api_v1_usuarios
  get_api_v1_profesores
  get_api_v1_materias_profesores_disponibles
  get_api_v1_estudiantes
  get_api_v1_cursos
  get_api_v1_materias
  get_api_v1_materias_mias
  get_api_v1_gestiones_escolares

Tools que requieren id (NO estan en el catalogo; van a LLM):
  *_id, *_id_periodos, *_id_asignaciones, *_id_paralelos, *_id_inscripciones, etc.
"""
import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EntradaCatalogo:
    """Palabras/frases clave -> herramienta descubierta + argumentos fijos."""

    palabras_clave: tuple[str, ...]
    nombre_herramienta: str
    argumentos: dict[str, Any]


# Orden importa: entradas mas especificas primero (ej. "profesores activos"
# antes que el generico "activos").
CATALOGO: tuple[EntradaCatalogo, ...] = (
    # --- Profesores (API dedicada) ---
    EntradaCatalogo(
        ("profesores activos", "profesores activo", "listar profesores activos"),
        "get_api_v1_profesores",
        {"activo": True},
    ),
    EntradaCatalogo(
        ("profesores inactivos", "profesores inactivo"),
        "get_api_v1_profesores",
        {"activo": False},
    ),
    EntradaCatalogo(
        (
            "lista de profesores",
            "listar profesores",
            "mostrar profesores",
            "profesores del tenant",
            "dame los profesores",
        ),
        "get_api_v1_profesores",
        {},
    ),
    EntradaCatalogo(
        (
            "profesores disponibles",
            "catalogo de profesores",
            "profesores para materias",
        ),
        "get_api_v1_materias_profesores_disponibles",
        {},
    ),
    # --- Usuarios (roles / estado) ---
    EntradaCatalogo(
        ("usuarios profesores", "usuarios con rol profesor"),
        "get_api_v1_usuarios",
        {"rol": "PROFESOR"},
    ),
    EntradaCatalogo(
        (
            "lista de administradores",
            "listar administradores",
            "usuarios admin",
            "usuarios administradores",
            "administradores del tenant",
            "administradores",
            "administrador",
        ),
        "get_api_v1_usuarios",
        {"rol": "ADMIN"},
    ),
    EntradaCatalogo(
        ("usuarios activos", "usuarios activo", "lista de usuarios activos"),
        "get_api_v1_usuarios",
        {"activo": True},
    ),
    EntradaCatalogo(
        ("usuarios inactivos", "usuarios inactivo", "lista de usuarios inactivos"),
        "get_api_v1_usuarios",
        {"activo": False},
    ),
    # Genericos de estado (solo si no matcheo algo mas especifico arriba)
    EntradaCatalogo(("activos", "activo"), "get_api_v1_usuarios", {"activo": True}),
    EntradaCatalogo(
        ("inactivos", "inactivo", "desactivados", "desactivado"),
        "get_api_v1_usuarios",
        {"activo": False},
    ),
    EntradaCatalogo(
        ("lista de usuarios", "listar usuarios", "mostrar usuarios", "dame los usuarios"),
        "get_api_v1_usuarios",
        {},
    ),
    # --- Estudiantes ---
    EntradaCatalogo(
        (
            "lista de estudiantes",
            "listar estudiantes",
            "mostrar estudiantes",
            "estudiantes del tenant",
            "dame los estudiantes",
        ),
        "get_api_v1_estudiantes",
        {},
    ),
    # --- Cursos ---
    EntradaCatalogo(
        (
            "lista de cursos",
            "listar cursos",
            "mostrar cursos",
            "cursos del tenant",
            "dame los cursos",
        ),
        "get_api_v1_cursos",
        {},
    ),
    # --- Materias ---
    EntradaCatalogo(
        (
            "lista de materias",
            "listar materias",
            "mostrar materias",
            "materias del tenant",
            "dame las materias",
        ),
        "get_api_v1_materias",
        {},
    ),
    EntradaCatalogo(
        ("mis materias", "materias mias", "materias asignadas a mi", "materias del usuario"),
        "get_api_v1_materias_mias",
        {},
    ),
    # --- Gestiones escolares (listado; periodos/secciones por id -> LLM) ---
    EntradaCatalogo(
        (
            "lista de gestiones",
            "listar gestiones",
            "mostrar gestiones",
            "gestiones escolares",
            "gestiones del tenant",
            "dame las gestiones",
        ),
        "get_api_v1_gestiones_escolares",
        {},
    ),
)


# Si la pregunta trae filtro concreto (curso/paralelo/asignaciones/periodos…),
# el catalogo NO aplica: un listado generico seria incorrecto (debe ir a ReAct).
# OJO: no incluir aqui "materias"/"gestiones"/"estudiantes" solos — son frases
# validas de listado KEYWORD ("lista de materias", "gestiones escolares").
_CONTEXTOS_QUE_REQUIEREN_LLM = (
    "curso",
    "cursos",
    "paralelo",
    "paralelos",
    "asignad",  # asignado, asignada, asignaciones
    "periodo",
    "periodos",
    "inscrip",  # inscripcion, inscripciones
    "evaluacion",
    "evaluaciones",
)

# Frases de listado global de cursos: contienen la palabra "cursos" pero NO son filtro.
_LISTADOS_PUROS_DE_CURSOS = (
    "lista de cursos",
    "listar cursos",
    "mostrar cursos",
    "cursos del tenant",
    "dame los cursos",
)


def _contiene_palabra(texto: str, palabra: str) -> bool:
    """Coincidencia por palabra completa (\\b), o prefijo para 'asignad'/'inscrip'."""
    if palabra in ("asignad", "inscrip"):
        return palabra in texto
    return re.search(rf"\b{re.escape(palabra)}\b", texto) is not None


def _contiene_frase_o_palabra(texto: str, clave: str) -> bool:
    """Frases multi-palabra: substring; una sola palabra: borde de palabra."""
    clave = clave.lower()
    if " " in clave:
        return clave in texto
    return _contiene_palabra(texto, clave)


def _requiere_camino_llm(texto: str) -> bool:
    """True si hay filtro/contexto que un listado KEYWORD no puede resolver."""
    # "lista de cursos" es KEYWORD valido; "estudiantes del curso X" no.
    if any(frase in texto for frase in _LISTADOS_PUROS_DE_CURSOS):
        marcadores = [m for m in _CONTEXTOS_QUE_REQUIEREN_LLM if m not in ("curso", "cursos")]
        return any(_contiene_palabra(texto, m) for m in marcadores)

    return any(_contiene_palabra(texto, m) for m in _CONTEXTOS_QUE_REQUIEREN_LLM)


def buscar_en_catalogo(pregunta: str) -> EntradaCatalogo | None:
    """Primera entrada del catalogo aplicable; None => escalar al LLM (ReAct)."""
    texto = pregunta.lower()

    if _requiere_camino_llm(texto):
        return None

    for entrada in CATALOGO:
        if any(_contiene_frase_o_palabra(texto, palabra) for palabra in entrada.palabras_clave):
            return entrada
    return None


def herramientas_del_catalogo() -> frozenset[str]:
    """Nombres de tools referenciadas por el catalogo (util para tests/docs)."""
    return frozenset(e.nombre_herramienta for e in CATALOGO)
