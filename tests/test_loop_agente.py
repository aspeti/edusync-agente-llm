"""Tests unitarios de LoopAgente: caminos KEYWORD / LLM / NINGUNO.

Mockea Ollama (httpx.AsyncClient) y EduSync (ClienteEduSync). La regla que
se prueba en todos los casos es: el texto final SIEMPRE sale del
formateador por codigo, nunca del contenido que "dice" el modelo mockeado.
"""
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agente.loop_agente import LoopAgente

SPEC_UNA_TOOL = {
    "paths": {
        "/api/v1/usuarios": {
            "get": {"summary": "Lista los usuarios del tenant", "parameters": []},
        },
    }
}

USUARIOS_RESPUESTA = {"content": [{"nombreCompleto": "Roberto Diaz", "email": "roberto@edusync.local"}]}


class ClienteEduSyncFalso:
    """Doble de ClienteEduSync que no hace llamadas HTTP reales."""

    def __init__(self, spec: dict | None = None, resultado_llamada: dict | None = None):
        self._spec = spec if spec is not None else SPEC_UNA_TOOL
        self._resultado_llamada = resultado_llamada if resultado_llamada is not None else USUARIOS_RESPUESTA

    async def obtener_spec_openapi(self) -> dict:
        return self._spec

    async def llamar_endpoint(self, metodo: str, path: str, body=None, params=None) -> dict:
        return self._resultado_llamada


def _mock_respuesta_ollama(payload: dict[str, Any]) -> MagicMock:
    respuesta = MagicMock()
    respuesta.raise_for_status = MagicMock()
    respuesta.json = MagicMock(return_value=payload)
    return respuesta


def _mock_cliente_http(respuestas: list[dict[str, Any]]) -> AsyncMock:
    """Un mock de una unica instancia de httpx.AsyncClient usada dentro de un `async with`."""
    cliente = AsyncMock()
    cliente.post = AsyncMock(side_effect=[_mock_respuesta_ollama(r) for r in respuestas])
    cliente.__aenter__ = AsyncMock(return_value=cliente)
    cliente.__aexit__ = AsyncMock(return_value=False)
    return cliente


def _respuesta_sin_tools(texto: str = "no importa, el codigo redacta la respuesta") -> dict[str, Any]:
    return {
        "message": {"role": "assistant", "content": texto, "tool_calls": []},
        "done_reason": "stop",
    }


def _respuesta_tool_call(nombre_tool: str, argumentos: dict[str, Any] | None = None, id_llamada: str = "call_1") -> dict[str, Any]:
    return {
        "message": {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": id_llamada, "function": {"name": nombre_tool, "arguments": argumentos or {}}}
            ],
        },
        "done_reason": "tool_calls",
    }


def _crear_loop(cliente_edusync, max_turnos: int = 5, ia_habilitada: bool = True) -> LoopAgente:
    return LoopAgente(
        cliente_edusync,
        "http://localhost:11434",
        "llama3.1:8b",
        max_turnos=max_turnos,
        ia_habilitada=ia_habilitada,
    )


async def test_camino_keyword_no_llama_al_modelo():
    """Si la pregunta matchea el catalogo, nunca se debe invocar a Ollama."""
    cliente_edusync = ClienteEduSyncFalso()

    with patch("agente.loop_agente.httpx.AsyncClient") as mock_async_client:
        loop_agente = _crear_loop(cliente_edusync)
        resultado = await loop_agente.consultar("Dame los usuarios activos")

    assert mock_async_client.call_count == 0
    assert resultado.camino == "KEYWORD"
    assert resultado.turnos == 0
    assert resultado.herramientas_usadas == ["get_api_v1_usuarios"]
    assert resultado.fuente == "GET /api/v1/usuarios"
    assert "Roberto Diaz" in resultado.respuesta
    assert "roberto@edusync.local" in resultado.respuesta


async def test_camino_llm_elige_herramienta_y_el_codigo_redacta():
    """Sin match de catalogo, el modelo elige la tool pero el texto lo arma el codigo."""
    cliente_edusync = ClienteEduSyncFalso()

    with patch(
        "agente.loop_agente.httpx.AsyncClient",
        return_value=_mock_cliente_http([_respuesta_tool_call("get_api_v1_usuarios")]),
    ):
        loop_agente = _crear_loop(cliente_edusync)
        resultado = await loop_agente.consultar("¿Quienes estan registrados en el sistema?")

    assert resultado.camino == "LLM"
    assert resultado.turnos == 1
    assert resultado.herramientas_usadas == ["get_api_v1_usuarios"]
    assert resultado.fuente == "GET /api/v1/usuarios"
    # La respuesta viene del formateador, no del "content" que devolvio el mock de Ollama.
    assert "Roberto Diaz" in resultado.respuesta


async def test_llm_sin_tool_calls_devuelve_fuera_de_alcance():
    cliente_edusync = ClienteEduSyncFalso()

    with patch(
        "agente.loop_agente.httpx.AsyncClient",
        return_value=_mock_cliente_http([_respuesta_sin_tools()]),
    ):
        loop_agente = _crear_loop(cliente_edusync)
        resultado = await loop_agente.consultar("¿Cual es la capital de Bolivia?")

    assert resultado.camino == "LLM"
    assert resultado.herramientas_usadas == []
    assert resultado.fuente is None
    assert "no puedo responder" in resultado.respuesta.lower()


async def test_ia_deshabilitada_sin_match_de_catalogo_no_llama_al_modelo():
    cliente_edusync = ClienteEduSyncFalso()

    with patch("agente.loop_agente.httpx.AsyncClient") as mock_async_client:
        loop_agente = _crear_loop(cliente_edusync, ia_habilitada=False)
        resultado = await loop_agente.consultar("¿Cuantas matriculas hay este semestre?")

    assert mock_async_client.call_count == 0
    assert resultado.camino == "NINGUNO"
    assert resultado.herramientas_usadas == []
    assert "no puedo responder" in resultado.respuesta.lower()


async def test_ia_deshabilitada_pero_con_match_de_catalogo_si_responde():
    """El catalogo sigue funcionando aunque IA_HABILITADA sea false."""
    cliente_edusync = ClienteEduSyncFalso()

    with patch("agente.loop_agente.httpx.AsyncClient") as mock_async_client:
        loop_agente = _crear_loop(cliente_edusync, ia_habilitada=False)
        resultado = await loop_agente.consultar("Lista de profesores")

    assert mock_async_client.call_count == 0
    assert resultado.camino == "KEYWORD"
    assert resultado.herramientas_usadas == ["get_api_v1_usuarios"]


async def test_herramienta_desconocida_reintenta_y_luego_acierta():
    cliente_edusync = ClienteEduSyncFalso()

    with patch(
        "agente.loop_agente.httpx.AsyncClient",
        side_effect=[
            _mock_cliente_http([_respuesta_tool_call("tool_que_no_existe")]),
            _mock_cliente_http([_respuesta_tool_call("get_api_v1_usuarios")]),
        ],
    ):
        loop_agente = _crear_loop(cliente_edusync, max_turnos=5)
        resultado = await loop_agente.consultar("Pregunta rara")

    assert resultado.camino == "LLM"
    assert resultado.turnos == 2
    assert resultado.herramientas_usadas == ["get_api_v1_usuarios"]
    assert "Roberto Diaz" in resultado.respuesta


async def test_limite_max_turnos_sin_herramienta_valida():
    cliente_edusync = ClienteEduSyncFalso()
    max_turnos = 2

    respuestas_por_turno = [
        _mock_cliente_http([_respuesta_tool_call("tool_que_no_existe")]) for _ in range(max_turnos)
    ]

    with patch("agente.loop_agente.httpx.AsyncClient", side_effect=respuestas_por_turno):
        loop_agente = _crear_loop(cliente_edusync, max_turnos=max_turnos)
        resultado = await loop_agente.consultar("¿Cuantos usuarios hay?")

    assert resultado.camino == "LLM"
    assert resultado.turnos == max_turnos
    assert resultado.herramientas_usadas == []
    assert "no puedo responder" in resultado.respuesta.lower()


async def test_edusync_no_disponible_devuelve_camino_ninguno():
    class ClienteEduSyncCaido(ClienteEduSyncFalso):
        async def obtener_spec_openapi(self) -> dict:
            raise RuntimeError("EduSync no disponible")

    with patch("agente.loop_agente.httpx.AsyncClient") as mock_async_client:
        loop_agente = _crear_loop(ClienteEduSyncCaido())
        resultado = await loop_agente.consultar("Dame los usuarios activos")

    assert mock_async_client.call_count == 0
    assert resultado.camino == "NINGUNO"
    assert "no se pudo conectar" in resultado.respuesta.lower()
