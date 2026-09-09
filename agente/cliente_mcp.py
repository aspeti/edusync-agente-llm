"""Cliente MCP — descubre y ejecuta tools del servidor EduSync (stdio).

Puente:
  MCP list_tools / call_tool  <->  HerramientaLlm + Ejecutor (JSON string)
"""
from __future__ import annotations

import json
import logging
import re
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from agente.modelos import HerramientaLlm, LlamadaHerramienta, ParametroHerramienta

logger = logging.getLogger(__name__)

_HTTP_EN_DESC = re.compile(r"^\[([A-Z]+)\s+([^\]]+)\]\s*(.*)$", re.DOTALL)

_SERVIDOR = StdioServerParameters(
    command=sys.executable,
    args=["-m", "agente.servidor_mcp"],
    cwd=str(Path(__file__).resolve().parent.parent),
)


class ConexionMCP:
    """Sesion MCP con el servidor edusync (proceso hijo por stdio)."""

    def __init__(self) -> None:
        self._stack = AsyncExitStack()
        self.sesion: ClientSession | None = None

    async def abrir(self) -> ConexionMCP:
        lectura, escritura = await self._stack.enter_async_context(stdio_client(_SERVIDOR))
        self.sesion = await self._stack.enter_async_context(ClientSession(lectura, escritura))
        await self.sesion.initialize()
        logger.info("Conexion MCP con servidor edusync abierta")
        return self

    async def cerrar(self) -> None:
        await self._stack.aclose()
        self.sesion = None
        logger.info("Conexion MCP cerrada")

    async def descubrir_herramientas(self) -> list[HerramientaLlm]:
        """list_tools -> lista HerramientaLlm (compatible con LoopAgente)."""
        assert self.sesion is not None
        respuesta = await self.sesion.list_tools()
        herramientas: list[HerramientaLlm] = []
        for tool in respuesta.tools:
            input_schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema") or {}
            descripcion_cruda = tool.description or ""
            metodo, path, descripcion = _parsear_descripcion(descripcion_cruda)
            herramientas.append(
                HerramientaLlm(
                    nombre=tool.name,
                    descripcion=descripcion or descripcion_cruda,
                    parametros=_parametros_desde_schema(input_schema),
                    metodo_http=metodo,
                    path=path,
                )
            )
        logger.info("Tools descubiertas via MCP: %d", len(herramientas))
        return herramientas

    async def ejecutar_tool(self, nombre: str, argumentos: dict[str, Any]) -> str:
        """call_tool -> JSON string (mismo contrato que EjecutorTools.ejecutar)."""
        assert self.sesion is not None
        resultado = await self.sesion.call_tool(nombre, argumentos)
        texto = ""
        if resultado.content:
            primer = resultado.content[0]
            texto = getattr(primer, "text", None) or str(primer)
        if getattr(resultado, "isError", False) or getattr(resultado, "is_error", False):
            return json.dumps({"error": (texto or "error MCP")[:500]}, ensure_ascii=False)
        if not texto:
            return "{}"
        # El servidor ya suele devolver JSON string; normalizamos.
        try:
            json.loads(texto)
            return texto
        except json.JSONDecodeError:
            return json.dumps({"resultado": texto}, ensure_ascii=False)


class EjecutorMCP:
    """Adaptador: misma interfaz async que EjecutorTools, pero via MCP."""

    def __init__(self, conexion: ConexionMCP, herramientas: list[HerramientaLlm]):
        self._conexion = conexion
        self._mapa = {h.nombre: h for h in herramientas}

    async def ejecutar(self, llamada: LlamadaHerramienta) -> str:
        if llamada.nombre_herramienta not in self._mapa:
            return json.dumps({"error": "herramienta no disponible"}, ensure_ascii=False)
        logger.info("Ejecutando herramienta via MCP: %s", llamada.nombre_herramienta)
        return await self._conexion.ejecutar_tool(llamada.nombre_herramienta, llamada.argumentos)


def _parsear_descripcion(descripcion: str) -> tuple[str, str, str]:
    match = _HTTP_EN_DESC.match(descripcion.strip())
    if not match:
        return "MCP", f"mcp://{descripcion[:40]}", descripcion
    return match.group(1), match.group(2), match.group(3).strip()


def _parametros_desde_schema(schema: dict[str, Any]) -> list[ParametroHerramienta]:
    propiedades = schema.get("properties") or {}
    requeridos = set(schema.get("required") or [])
    parametros: list[ParametroHerramienta] = []
    for nombre, prop in propiedades.items():
        if not isinstance(prop, dict):
            prop = {}
        parametros.append(
            ParametroHerramienta(
                nombre=nombre,
                tipo=prop.get("type", "string"),
                descripcion=prop.get("description", "") or "",
                requerido=nombre in requeridos,
            )
        )
    return parametros
