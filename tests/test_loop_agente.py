"""Tests unitarios de LoopAgente: KEYWORD / LLM ReAct multipaso / NINGUNO.

Mockea Ollama (httpx.AsyncClient) y EduSync (ClienteEduSync).
"""
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from agente.loop_agente import LoopAgente

SPEC_UNA_TOOL = {
    "paths": {
        "/api/v1/usuarios": {
            "get": {"summary": "Lista los usuarios del tenant", "parameters": []},
        },
    }
}

SPEC_GESTIONES_Y_PERIODOS = {
    "paths": {
        "/api/v1/gestiones-escolares": {
            "get": {
                "summary": "Listar Gestiones Escolares",
                "parameters": [
                    {"name": "q", "in": "query", "schema": {"type": "string"}},
                ],
            },
        },
        "/api/v1/gestiones-escolares/{id}/periodos": {
            "get": {
                "summary": "Listar periodos de una Gestion Escolar",
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                ],
            },
        },
    }
}

USUARIOS_RESPUESTA = {"content": [{"nombreCompleto": "Roberto Diaz", "email": "roberto@edusync.local"}]}
GESTION_ID = "gestion-2026-uuid"
GESTIONES_RESPUESTA = {
    "content": [{"id": GESTION_ID, "nombre": "2026", "estado": "PLANIFICACION"}]
}
PERIODOS_RESPUESTA = [
    {"id": "p1", "nombre": "1T", "estado": "ABIERTO", "fechaInicio": "2026-02-03", "fechaFin": "2026-05-30"},
    {"id": "p2", "nombre": "2T", "estado": "CERRADO", "fechaInicio": "2026-06-01", "fechaFin": "2026-08-29"},
]


class ClienteEduSyncFalso:
    """Doble de ClienteEduSync que no hace llamadas HTTP reales."""

    def __init__(self, spec: dict | None = None, resultado_llamada: dict | list | None = None):
        self._spec = spec if spec is not None else SPEC_UNA_TOOL
        self._resultado_llamada = resultado_llamada if resultado_llamada is not None else USUARIOS_RESPUESTA
        self.llamadas: list[tuple] = []

    async def obtener_spec_openapi(self) -> dict:
        return self._spec

    async def llamar_endpoint(self, metodo: str, path: str, body=None, params=None) -> dict | list:
        self.llamadas.append((metodo, path, params, body))
        if isinstance(self._resultado_llamada, dict) and path in self._resultado_llamada:
            return self._resultado_llamada[path]
        if "/periodos" in path:
            return PERIODOS_RESPUESTA
        if "gestiones-escolares" in path and "{id}" not in path and path.count("/") <= 4:
            return GESTIONES_RESPUESTA
        return self._resultado_llamada  # type: ignore[return-value]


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


def _respuesta_sin_tools(texto: str = "") -> dict[str, Any]:
    return {
        "message": {"role": "assistant", "content": texto, "tool_calls": []},
        "done_reason": "stop",
    }


def _respuesta_tool_call(
    nombre_tool: str,
    argumentos: dict[str, Any] | None = None,
    id_llamada: str = "call_1",
) -> dict[str, Any]:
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
    cliente_edusync = ClienteEduSyncFalso()

    with patch("agente.loop_agente.httpx.AsyncClient") as mock_async_client:
        loop_agente = _crear_loop(cliente_edusync)
        resultado = await loop_agente.consultar("Dame los usuarios activos")

    assert mock_async_client.call_count == 0
    assert resultado.camino == "KEYWORD"
    assert resultado.turnos == 0
    assert resultado.herramientas_usadas == ["get_api_v1_usuarios"]
    assert "Roberto Diaz" in resultado.respuesta


async def test_camino_llm_tool_luego_texto_del_modelo():
    """ReAct: tool -> observacion -> texto final del modelo."""
    cliente_edusync = ClienteEduSyncFalso()

    with patch(
        "agente.loop_agente.httpx.AsyncClient",
        side_effect=[
            _mock_cliente_http([_respuesta_tool_call("get_api_v1_usuarios")]),
            _mock_cliente_http([_respuesta_sin_tools("Usuarios: Roberto Diaz (roberto@edusync.local)")]),
        ],
    ):
        loop_agente = _crear_loop(cliente_edusync)
        resultado = await loop_agente.consultar("¿Quienes estan registrados en el sistema?")

    assert resultado.camino == "LLM"
    assert resultado.turnos == 2
    assert resultado.herramientas_usadas == ["get_api_v1_usuarios"]
    assert "Roberto Diaz" in resultado.respuesta


async def test_camino_llm_sin_texto_usa_formateador():
    """Si el modelo no redacta tras la tool, se usa la plantilla de codigo."""
    cliente_edusync = ClienteEduSyncFalso()

    with patch(
        "agente.loop_agente.httpx.AsyncClient",
        side_effect=[
            _mock_cliente_http([_respuesta_tool_call("get_api_v1_usuarios")]),
            _mock_cliente_http([_respuesta_sin_tools("")]),
        ],
    ):
        loop_agente = _crear_loop(cliente_edusync)
        resultado = await loop_agente.consultar("lista usuarios")

    assert resultado.camino == "LLM"
    assert "Roberto Diaz" in resultado.respuesta
    assert "Usuarios encontrados" in resultado.respuesta


async def test_llm_sin_tool_calls_devuelve_fuera_de_alcance():
    cliente_edusync = ClienteEduSyncFalso()

    with patch(
        "agente.loop_agente.httpx.AsyncClient",
        return_value=_mock_cliente_http([_respuesta_sin_tools("hola")]),
    ):
        loop_agente = _crear_loop(cliente_edusync)
        resultado = await loop_agente.consultar("¿Cual es la capital de Bolivia?")

    assert resultado.camino == "LLM"
    assert resultado.herramientas_usadas == []
    assert "no puedo responder" in resultado.respuesta.lower()


async def test_ia_deshabilitada_sin_match_de_catalogo_no_llama_al_modelo():
    cliente_edusync = ClienteEduSyncFalso()

    with patch("agente.loop_agente.httpx.AsyncClient") as mock_async_client:
        loop_agente = _crear_loop(cliente_edusync, ia_habilitada=False)
        resultado = await loop_agente.consultar("¿Cuantas matriculas hay este semestre?")

    assert mock_async_client.call_count == 0
    assert resultado.camino == "NINGUNO"


async def test_ia_deshabilitada_pero_con_match_de_catalogo_si_responde():
    cliente_edusync = ClienteEduSyncFalso()

    with patch("agente.loop_agente.httpx.AsyncClient") as mock_async_client:
        loop_agente = _crear_loop(cliente_edusync, ia_habilitada=False)
        resultado = await loop_agente.consultar("Dame los usuarios activos")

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
            _mock_cliente_http([_respuesta_sin_tools("Listo: Roberto Diaz")]),
        ],
    ):
        loop_agente = _crear_loop(cliente_edusync, max_turnos=5)
        resultado = await loop_agente.consultar("Pregunta rara")

    assert resultado.camino == "LLM"
    assert resultado.turnos == 3
    assert "get_api_v1_usuarios" in resultado.herramientas_usadas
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
    assert "limite" in resultado.respuesta.lower() or "no puedo responder" in resultado.respuesta.lower()


async def test_multipaso_gestiones_luego_periodos():
    """ReAct: gestiones(q=2026) -> periodos(id) -> texto final."""
    cliente_edusync = ClienteEduSyncFalso(
        spec=SPEC_GESTIONES_Y_PERIODOS,
        resultado_llamada={
            "/api/v1/gestiones-escolares": GESTIONES_RESPUESTA,
        },
    )

    with patch(
        "agente.loop_agente.httpx.AsyncClient",
        side_effect=[
            _mock_cliente_http(
                [_respuesta_tool_call("get_api_v1_gestiones_escolares", {"q": "2026"}, id_llamada="c1")]
            ),
            _mock_cliente_http(
                [
                    _respuesta_tool_call(
                        "get_api_v1_gestiones_escolares_id_periodos",
                        {"id": GESTION_ID},
                        id_llamada="c2",
                    )
                ]
            ),
            _mock_cliente_http(
                [
                    _respuesta_sin_tools(
                        "Periodos abiertos de la gestion 2026: 1T (ABIERTO) del 2026-02-03 al 2026-05-30."
                    )
                ]
            ),
        ],
    ):
        loop_agente = _crear_loop(cliente_edusync)
        resultado = await loop_agente.consultar(
            "muestrame los periodos abiertos para la gestion escolar 2026"
        )

    assert resultado.camino == "LLM"
    assert resultado.turnos == 3
    assert resultado.herramientas_usadas == [
        "get_api_v1_gestiones_escolares",
        "get_api_v1_gestiones_escolares_id_periodos",
    ]
    assert "1T" in resultado.respuesta
    assert resultado.fuente is not None
    assert "gestiones-escolares" in resultado.fuente
    assert "periodos" in resultado.fuente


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
