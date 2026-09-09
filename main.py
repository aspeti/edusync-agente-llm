"""Punto de entrada del agente de EduSync.

Modo CLI:
    python main.py "¿Existe un usuario llamado Roberto en el sistema?"

Modo servidor FastAPI:
    uvicorn main:app --reload --port 8090

MCP (opcional, MCP_HABILITADO=true):
    Las tools se descubren/ejecutan via `python -m agente.servidor_mcp`.
"""
import asyncio
import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from agente.cliente_edusync import ClienteEduSync, EduSyncNoDisponibleError
from agente.descubridor_tools import DescubridorTools
from agente.loop_agente import LoopAgente
from config import settings

# Import diferido: sin el paquete `mcp` el API sigue funcionando si MCP_HABILITADO=false.
try:
    from agente.cliente_mcp import ConexionMCP
except ModuleNotFoundError:  # pragma: no cover - entorno sin dependencia mcp
    ConexionMCP = None  # type: ignore[misc, assignment]

logging.basicConfig(
    level=getattr(logging, settings.agente_log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


def _crear_cliente_edusync() -> ClienteEduSync:
    return ClienteEduSync(
        base_url=settings.edusync_base_url,
        email=settings.edusync_admin_email,
        password=settings.edusync_admin_password,
    )


def _crear_loop_agente(
    cliente: ClienteEduSync, conexion_mcp: ConexionMCP | None = None
) -> LoopAgente:
    return LoopAgente(
        cliente_edusync=cliente,
        ollama_base_url=settings.ollama_base_url,
        ollama_model=settings.ollama_model,
        max_turnos=settings.agente_max_turnos,
        timeout_seconds=settings.ollama_timeout_seconds,
        ia_habilitada=settings.ia_habilitada,
        conexion_mcp=conexion_mcp,
    )


# ---------------------------------------------------------------------------
# Modo servidor FastAPI
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Autentica EduSync y, si MCP_HABILITADO, abre la sesion MCP."""
    cliente = _crear_cliente_edusync()
    conexion_mcp: ConexionMCP | None = None
    try:
        await cliente.autenticar()
    except EduSyncNoDisponibleError as exc:
        logger.error(str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error("No se pudo autenticar contra EduSync al arrancar: %s", exc)

    if settings.mcp_habilitado:
        if ConexionMCP is None:
            logger.error("MCP_HABILITADO=true pero falta el paquete 'mcp' en el venv")
        else:
            try:
                conexion_mcp = await ConexionMCP().abrir()
                logger.info("MCP habilitado: tools via servidor stdio")
            except Exception as exc:  # noqa: BLE001
                logger.error("No se pudo abrir MCP (se usara OpenAPI local): %s", exc)
                conexion_mcp = None

    app.state.cliente_edusync = cliente
    app.state.conexion_mcp = conexion_mcp
    app.state.loop_agente = _crear_loop_agente(cliente, conexion_mcp)

    yield

    if conexion_mcp is not None:
        await conexion_mcp.cerrar()
    await cliente.cerrar()


app = FastAPI(title="EduSync Agente LLM", lifespan=lifespan)


class PreguntaEntrada(BaseModel):
    pregunta: str


class RespuestaSalida(BaseModel):
    respuesta: str
    herramientas_usadas: list[str]
    turnos: int
    camino: str
    fuente: str | None = None


@app.post("/consultar", response_model=RespuestaSalida)
async def consultar(entrada: PreguntaEntrada) -> RespuestaSalida:
    """Recibe una pregunta en lenguaje natural y devuelve la respuesta del agente."""
    loop_agente: LoopAgente = app.state.loop_agente
    resultado = await loop_agente.consultar(entrada.pregunta)
    return RespuestaSalida(**resultado.model_dump())


@app.get("/herramientas")
async def listar_herramientas() -> list[dict]:
    """Devuelve las herramientas (via MCP si esta activo, si no via OpenAPI)."""
    conexion_mcp: ConexionMCP | None = getattr(app.state, "conexion_mcp", None)
    if conexion_mcp is not None:
        try:
            herramientas = await conexion_mcp.descubrir_herramientas()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=503, detail=f"MCP no disponible: {exc}") from exc
        return [herramienta.model_dump() for herramienta in herramientas]

    cliente: ClienteEduSync = app.state.cliente_edusync
    try:
        herramientas = await DescubridorTools(cliente).descubrir()
    except EduSyncNoDisponibleError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return [herramienta.model_dump() for herramienta in herramientas]


# ---------------------------------------------------------------------------
# Modo CLI
# ---------------------------------------------------------------------------


async def _ejecutar_cli(pregunta: str) -> None:
    cliente = _crear_cliente_edusync()
    conexion_mcp: ConexionMCP | None = None
    try:
        await cliente.autenticar()
    except EduSyncNoDisponibleError as exc:
        print(str(exc))
        return
    except Exception as exc:  # noqa: BLE001
        print(f"No se pudo autenticar contra EduSync: {exc}")
        return

    if settings.mcp_habilitado:
        if ConexionMCP is None:
            print("MCP_HABILITADO=true pero falta el paquete 'mcp' en el venv")
        else:
            try:
                conexion_mcp = await ConexionMCP().abrir()
                print("(MCP habilitado: tools via servidor stdio)")
            except Exception as exc:  # noqa: BLE001
                print(f"No se pudo abrir MCP, se usa OpenAPI local: {exc}")
                conexion_mcp = None

    try:
        loop_agente = _crear_loop_agente(cliente, conexion_mcp)
        resultado = await loop_agente.consultar(pregunta)
        print(f"\nPregunta: {pregunta}")
        print(f"Camino: {resultado.camino}")
        if resultado.herramientas_usadas:
            print(f"Herramienta: {', '.join(resultado.herramientas_usadas)}")
        if resultado.fuente:
            print(f"Fuente: {resultado.fuente}")
        print(f"Respuesta: {resultado.respuesta}")
        print(f"(turnos de modelo usados: {resultado.turnos})\n")
    finally:
        if conexion_mcp is not None:
            await conexion_mcp.cerrar()
        await cliente.cerrar()


def main() -> None:
    if len(sys.argv) < 2:
        print('Uso: python main.py "tu pregunta en lenguaje natural"')
        sys.exit(1)

    pregunta = " ".join(sys.argv[1:])
    asyncio.run(_ejecutar_cli(pregunta))


if __name__ == "__main__":
    main()
