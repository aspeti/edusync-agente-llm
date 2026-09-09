"""Servidor MCP de EduSync — publica las tools REST descubiertas desde OpenAPI.

El agente (u otro cliente MCP) las descubre con list_tools y las ejecuta con
call_tool, sin importar EjecutorTools. Transporte: stdio (JSON-RPC).

Ejecutar / inspeccionar:
    python -m agente.servidor_mcp
    npx @modelcontextprotocol/inspector python -m agente.servidor_mcp
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import logging
import sys
from pathlib import Path
from typing import Any

# Permite `python -m agente.servidor_mcp` desde la raiz del proyecto.
_RAIZ = Path(__file__).resolve().parent.parent
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

from mcp.server.mcpserver.server import MCPServer

from agente.cliente_edusync import ClienteEduSync
from agente.descubridor_tools import DescubridorTools
from agente.ejecutor_tools import EjecutorTools
from agente.modelos import HerramientaLlm, LlamadaHerramienta
from config import settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s - %(message)s")
logger = logging.getLogger("agente.servidor_mcp")

mcp = MCPServer("edusync")

_TIPOS_PYTHON = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def _correr_async(coro):
    """Ejecuta una corutina en un event loop propio (seguro desde el loop del MCP)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result(timeout=120)


def _descubrir_herramientas() -> list[HerramientaLlm]:
    """Una sola corrida async: autentica, lee OpenAPI y cierra el cliente."""

    async def _go() -> list[HerramientaLlm]:
        cliente = ClienteEduSync(
            base_url=settings.edusync_base_url,
            email=settings.edusync_admin_email,
            password=settings.edusync_admin_password,
        )
        try:
            await cliente.autenticar()
            return await DescubridorTools(cliente).descubrir()
        finally:
            await cliente.cerrar()

    return asyncio.run(_go())


def _ejecutar_herramienta(herramienta: HerramientaLlm, argumentos: dict[str, Any]) -> str:
    """Cada call_tool crea su propio ClienteEduSync (evita 'Event loop is closed')."""

    async def _go() -> str:
        cliente = ClienteEduSync(
            base_url=settings.edusync_base_url,
            email=settings.edusync_admin_email,
            password=settings.edusync_admin_password,
        )
        try:
            await cliente.autenticar()
            ejecutor = EjecutorTools(cliente, [herramienta])
            llamada = LlamadaHerramienta(
                id="mcp",
                nombre_herramienta=herramienta.nombre,
                argumentos=argumentos,
            )
            return await ejecutor.ejecutar(llamada)
        finally:
            await cliente.cerrar()

    return _correr_async(_go())


def _construir_handler(herramienta: HerramientaLlm):
    """Crea una funcion con firma tipada a partir de los parametros OpenAPI."""
    parametros_inspect: list[inspect.Parameter] = []
    for param in herramienta.parametros:
        anotacion = _TIPOS_PYTHON.get(param.tipo, Any)
        if param.requerido:
            parametros_inspect.append(
                inspect.Parameter(
                    param.nombre,
                    inspect.Parameter.KEYWORD_ONLY,
                    annotation=anotacion,
                )
            )
        else:
            parametros_inspect.append(
                inspect.Parameter(
                    param.nombre,
                    inspect.Parameter.KEYWORD_ONLY,
                    default=None,
                    annotation=anotacion | None,
                )
            )

    firma = inspect.Signature(parametros_inspect)

    def handler(**kwargs: Any) -> str:
        argumentos = {k: v for k, v in kwargs.items() if v is not None}
        return _ejecutar_herramienta(herramienta, argumentos)

    handler.__name__ = herramienta.nombre
    handler.__doc__ = (
        f"[{herramienta.metodo_http} {herramienta.path}] {herramienta.descripcion}"
    )
    handler.__signature__ = firma  # type: ignore[attr-defined]
    return handler


def _registrar_tools() -> None:
    try:
        herramientas = _descubrir_herramientas()
    except Exception as exc:  # noqa: BLE001
        logger.error("No se pudieron descubrir tools de EduSync: %s", exc)
        return

    for herramienta in herramientas:
        handler = _construir_handler(herramienta)
        mcp.add_tool(
            handler,
            name=herramienta.nombre,
            description=handler.__doc__ or herramienta.descripcion,
        )
        logger.info("MCP tool registrada: %s", herramienta.nombre)

    logger.info("Servidor MCP edusync listo con %d tools", len(herramientas))


_registrar_tools()


if __name__ == "__main__":
    mcp.run(transport="stdio")
