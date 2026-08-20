"""Catalogo de palabras clave: resuelve preguntas frecuentes sin llamar al LLM.

Este es el "camino KEYWORD" de la tarea: si la pregunta del usuario contiene
una de las palabras exactas del catalogo, la herramienta y sus argumentos ya
se conocen de antemano y se ejecutan directo, sin gastar ni un turno de
modelo. Si ninguna palabra coincide, el agente escala al LLM (camino LLM)
para que elija la herramienta.
"""
import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EntradaCatalogo:
    """Una entrada del catalogo: palabras clave -> herramienta + argumentos fijos."""

    palabras_clave: tuple[str, ...]
    nombre_herramienta: str
    argumentos: dict[str, Any]


# Catalogo cerrado e intencionalmente pequeno: cada entrada representa una
# intencion muy comun que no necesita interpretacion de lenguaje natural.
# Las palabras se buscan como substring, en minusculas, sobre la pregunta.
CATALOGO: tuple[EntradaCatalogo, ...] = (
    EntradaCatalogo(("activos", "activo"), "get_api_v1_usuarios", {"activo": True}),
    EntradaCatalogo(("inactivos", "inactivo", "desactivados", "desactivado"), "get_api_v1_usuarios", {"activo": False}),
    EntradaCatalogo(("profesor", "profesores"), "get_api_v1_usuarios", {"rol": "PROFESOR"}),
    EntradaCatalogo(("administradores", "administrador", "admin"), "get_api_v1_usuarios", {"rol": "ADMIN"}),
)


def _contiene_palabra(texto: str, palabra: str) -> bool:
    """Coincidencia por palabra completa (con \\b), para que "activos" no matchee dentro de "inactivos"."""
    return re.search(rf"\b{re.escape(palabra)}\b", texto) is not None


def buscar_en_catalogo(pregunta: str) -> EntradaCatalogo | None:
    """Busca la primera entrada del catalogo cuya palabra clave aparezca en la pregunta.

    Es una coincidencia de texto simple e intencionalmente literal: si la
    pregunta usa un sinonimo o una parafrasis que no esta en `CATALOGO`, esta
    funcion no encuentra nada y el agente debe escalar al LLM.
    """
    texto = pregunta.lower()
    for entrada in CATALOGO:
        if any(_contiene_palabra(texto, palabra) for palabra in entrada.palabras_clave):
            return entrada
    return None
