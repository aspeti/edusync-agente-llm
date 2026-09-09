"""Orquestador del agente: decide el CAMINO (KEYWORD / LLM / NINGUNO).

- KEYWORD: catalogo de palabras clave; una tool + respuesta por plantilla (0 turnos).
- LLM: bucle ReAct multipaso (pensar -> actuar -> observar -> repetir), como Lab5.
  El modelo puede encadenar varias tools (ej. gestiones -> periodos) y, al final,
  redactar la respuesta en texto. Si el modelo no escribe texto tras usar tools,
  se cae al formateador por codigo con el ultimo resultado.
- NINGUNO: sin match de catalogo y IA apagada, o EduSync caido.
"""
import json
import logging
from typing import Any

import httpx

from agente.catalogo_keywords import buscar_en_catalogo
from agente.cliente_edusync import ClienteEduSync
from agente.descubridor_tools import DescubridorTools
from agente.ejecutor_tools import EjecutorTools
from agente.formateador_respuestas import formatear_resultado_tool, mensaje_fuera_de_alcance
from agente.modelos import HerramientaLlm, LlamadaHerramienta, MensajeConversacion, RespuestaAgente
from agente.resolutores_compuestos import (
    detectar_estudiantes_por_curso_paralelo,
    resolver_estudiantes_por_curso_paralelo,
)

try:
    from agente.cliente_mcp import ConexionMCP, EjecutorMCP
except ModuleNotFoundError:  # pragma: no cover
    ConexionMCP = None  # type: ignore[misc, assignment]
    EjecutorMCP = None  # type: ignore[misc, assignment]
logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "Eres el asistente de EduSync, una plataforma educativa SaaS multitenancy.\n"
    "Trabajas en bucle ReAct: puedes llamar herramientas, observar el JSON resultado "
    "y llamar otras hasta poder responder.\n"
    "\n"
    "Reglas criticas sobre ids y busqueda:\n"
    "- Los parametros de path llamados 'id' son UUIDs (ej. 8daf7b43-...). "
    "NUNCA pongas un anio (2026), un nombre propio o un codigo corto como id.\n"
    "- Para buscar gestiones escolares por anio o nombre usa get_api_v1_gestiones_escolares "
    "con el query param 'q' (ej. q=2026). NO uses 'anio' ni 'nombre' si no aparecen en el schema.\n"
    "- Flujo para periodos de una gestion (ej. 'periodos abiertos de 2026'):\n"
    "  1) get_api_v1_gestiones_escolares con q=2026\n"
    "  2) Lee el campo id UUID del item en content\n"
    "  3) get_api_v1_gestiones_escolares_id_periodos con ese id\n"
    "  4) Si piden abiertos, filtra estado=ABIERTO y responde en espanol\n"
    "- Flujo para cursos/materias asignados a un profesor (ej. 'que curso tiene el profesor Fabian'):\n"
    "  1) get_api_v1_profesores con q=Fabian (NO uses get_api_v1_usuarios para esto)\n"
    "  2) Lee el id UUID del profesor en content\n"
    "  3) get_api_v1_profesores_id_asignaciones con ese id\n"
    "  4) Resume cursos/materias/paralelos de las asignaciones en espanol\n"
    "- Flujo para estudiantes de un curso/paralelo (ej. 'estudiantes del curso 1ro de Secundaria A'):\n"
    "  NO uses solo get_api_v1_estudiantes (eso lista TODO el tenant).\n"
    "  1) get_api_v1_cursos con q= nombre del curso (ej. '1ro de Secundaria')\n"
    "  2) get_api_v1_cursos_id_paralelos con el id del curso; elige el paralelo (ej. A)\n"
    "  3) get_api_v1_estudiantes (lista candidatos)\n"
    "  4) Para cada estudiante (puedes pedir varias tools en el mismo turno): "
    "get_api_v1_estudiantes_id_inscripciones y filtra por cursoId y paraleloId\n"
    "  5) Responde SOLO los que coincidan (nombre), no todo el tenant\n"
    "- Solo usa argumentos que existan en el schema de la herramienta.\n"
    "- No inventes datos. Si una tool falla, lee el error y corrige (busca el UUID primero).\n"
    "- Cuando ya tengas la informacion, responde breve en espanol sin pedir mas tools.\n"
    "- Si ninguna tool cubre la pregunta, no llames a ninguna."
)


class LoopAgente:
    """Decide el camino (KEYWORD/LLM/NINGUNO) y orquesta tools (local o multipaso)."""

    def __init__(
        self,
        cliente_edusync: ClienteEduSync,
        ollama_base_url: str,
        ollama_model: str,
        max_turnos: int = 5,
        timeout_seconds: float = 120.0,
        ia_habilitada: bool = True,
        conexion_mcp: ConexionMCP | None = None,
    ):
        self._cliente_edusync = cliente_edusync
        self._ollama_base_url = ollama_base_url.rstrip("/")
        self._ollama_model = ollama_model
        self._max_turnos = max_turnos
        self._timeout_seconds = timeout_seconds
        self._ia_habilitada = ia_habilitada
        self._conexion_mcp = conexion_mcp

    async def _obtener_herramientas_y_ejecutor(self) -> tuple[list[HerramientaLlm], Any]:
        """Descubre tools por OpenAPI local o por MCP, segun haya conexion MCP."""
        if self._conexion_mcp is not None:
            if EjecutorMCP is None:
                raise RuntimeError("conexion MCP activa pero el paquete 'mcp' no esta disponible")
            herramientas = await self._conexion_mcp.descubrir_herramientas()
            return herramientas, EjecutorMCP(self._conexion_mcp, herramientas)

        herramientas = await DescubridorTools(self._cliente_edusync).descubrir()
        return herramientas, EjecutorTools(self._cliente_edusync, herramientas)

    async def consultar(self, pregunta: str) -> RespuestaAgente:
        """Responde una pregunta en lenguaje natural, mostrando siempre el camino usado.

        Nunca lanza excepciones al caller: cualquier fallo (EduSync caido,
        Ollama caido, limite de turnos) se traduce en una `RespuestaAgente`
        con un mensaje de error claro.
        """
        try:
            herramientas, ejecutor = await self._obtener_herramientas_y_ejecutor()
        except Exception as exc:  # noqa: BLE001 - se traduce a respuesta controlada
            logger.error("No se pudieron descubrir herramientas: %s", exc)
            return RespuestaAgente(
                respuesta=f"No se pudo conectar con EduSync/MCP: {exc}",
                herramientas_usadas=[],
                turnos=0,
                camino="NINGUNO",
                fuente=None,
            )

        mapa_herramientas = {h.nombre: h for h in herramientas}

        # --- Resolutor compuesto (codigo): estudiantes de un curso+paralelo ---
        deteccion = detectar_estudiantes_por_curso_paralelo(pregunta)
        if deteccion is not None:
            nombre_curso, paralelo = deteccion
            logger.info(
                "Camino KEYWORD (compuesto) - estudiantes curso=%s paralelo=%s",
                nombre_curso,
                paralelo,
            )
            try:
                return await resolver_estudiantes_por_curso_paralelo(
                    self._cliente_edusync, nombre_curso, paralelo
                )
            except Exception as exc:  # noqa: BLE001
                logger.error("Fallo el resolutor compuesto de estudiantes: %s", exc)
                return RespuestaAgente(
                    respuesta=f"No se pudo resolver la consulta de estudiantes: {exc}",
                    herramientas_usadas=[],
                    turnos=0,
                    camino="NINGUNO",
                    fuente=None,
                )

        # --- Camino KEYWORD: resuelve sin gastar ni un turno de modelo ---
        coincidencia = buscar_en_catalogo(pregunta)
        if coincidencia is not None:
            herramienta = mapa_herramientas.get(coincidencia.nombre_herramienta)
            if herramienta is not None:
                logger.info("Camino KEYWORD - herramienta=%s", herramienta.nombre)
                return await self._resolver_con_herramienta(
                    herramienta, coincidencia.argumentos, ejecutor, camino="KEYWORD", turnos=0
                )

        # --- Sin match de catalogo: si la IA esta apagada, no hay a donde escalar ---
        if not self._ia_habilitada:
            logger.info("IA deshabilitada (IA_HABILITADA=false) y la pregunta no coincide con el catalogo")
            return RespuestaAgente(
                respuesta=mensaje_fuera_de_alcance(herramientas),
                herramientas_usadas=[],
                turnos=0,
                camino="NINGUNO",
                fuente=None,
            )

        # --- Camino LLM: bucle ReAct multipaso ---
        return await self._resolver_con_llm(pregunta, herramientas, mapa_herramientas, ejecutor)

    async def _resolver_con_llm(
        self,
        pregunta: str,
        herramientas: list[HerramientaLlm],
        mapa_herramientas: dict[str, HerramientaLlm],
        ejecutor: Any,
    ) -> RespuestaAgente:
        """Bucle ReAct: tool -> observacion -> otra llamada al modelo, hasta texto final."""
        tools_ollama = DescubridorTools.a_formato_ollama(herramientas)
        mensajes: list[MensajeConversacion] = [
            MensajeConversacion(role="system", content=SYSTEM_PROMPT),
            MensajeConversacion(role="user", content=pregunta),
        ]

        herramientas_usadas: list[str] = []
        fuentes: list[str] = []
        ultimo_resultado_json: str | None = None
        ultimo_nombre_tool: str | None = None

        for turno in range(1, self._max_turnos + 1):
            try:
                data = await self._llamar_ollama(mensajes, tools_ollama)
            except Exception as exc:  # noqa: BLE001 - se traduce a respuesta controlada
                logger.error("Fallo la llamada a Ollama en el turno %d: %s", turno, exc)
                if ultimo_resultado_json and ultimo_nombre_tool:
                    return RespuestaAgente(
                        respuesta=formatear_resultado_tool(ultimo_nombre_tool, ultimo_resultado_json),
                        herramientas_usadas=herramientas_usadas,
                        turnos=turno,
                        camino="LLM",
                        fuente=" -> ".join(fuentes) if fuentes else None,
                    )
                return RespuestaAgente(
                    respuesta=f"Error al comunicarse con el modelo local: {exc}",
                    herramientas_usadas=herramientas_usadas,
                    turnos=turno,
                    camino="LLM",
                    fuente=" -> ".join(fuentes) if fuentes else None,
                )

            mensaje_modelo = data.get("message", {}) or {}
            tool_calls = mensaje_modelo.get("tool_calls") or []
            contenido = (mensaje_modelo.get("content") or "").strip()

            logger.info(
                "Turno %d/%d (ReAct) - tool_calls=%d - content_len=%d",
                turno,
                self._max_turnos,
                len(tool_calls),
                len(contenido),
            )

            # Sin tool calls: respuesta final (o fuera de alcance si nunca uso tools)
            if not tool_calls:
                if not herramientas_usadas:
                    return RespuestaAgente(
                        respuesta=mensaje_fuera_de_alcance(herramientas),
                        herramientas_usadas=[],
                        turnos=turno,
                        camino="LLM",
                        fuente=None,
                    )
                if contenido:
                    return RespuestaAgente(
                        respuesta=contenido,
                        herramientas_usadas=herramientas_usadas,
                        turnos=turno,
                        camino="LLM",
                        fuente=" -> ".join(fuentes) if fuentes else None,
                    )
                # Modelo corto sin texto: plantilla con el ultimo JSON
                assert ultimo_resultado_json is not None and ultimo_nombre_tool is not None
                return RespuestaAgente(
                    respuesta=formatear_resultado_tool(ultimo_nombre_tool, ultimo_resultado_json),
                    herramientas_usadas=herramientas_usadas,
                    turnos=turno,
                    camino="LLM",
                    fuente=" -> ".join(fuentes) if fuentes else None,
                )

            # Accion: ejecutar todas las tools pedidas en este turno (como Lab5)
            mensajes.append(
                MensajeConversacion(
                    role="assistant",
                    content=mensaje_modelo.get("content"),
                    tool_calls=tool_calls,
                )
            )

            for indice, llamada_cruda in enumerate(tool_calls):
                funcion = llamada_cruda.get("function", {}) or {}
                nombre_tool = funcion.get("name", "")
                id_llamada = llamada_cruda.get("id") or f"{nombre_tool}_{turno}_{indice}"
                herramienta = mapa_herramientas.get(nombre_tool)
                argumentos = self._parsear_argumentos(funcion.get("arguments", {}))

                if herramienta is None:
                    logger.info("Herramienta desconocida: %s (turno %d)", nombre_tool, turno)
                    resultado_json = json.dumps({"error": "herramienta no disponible"}, ensure_ascii=False)
                else:
                    logger.info("ReAct accion - herramienta=%s args=%s", herramienta.nombre, argumentos)
                    llamada = LlamadaHerramienta(
                        id=id_llamada,
                        nombre_herramienta=herramienta.nombre,
                        argumentos=argumentos,
                    )
                    resultado_json = await ejecutor.ejecutar(llamada)
                    herramientas_usadas.append(herramienta.nombre)
                    fuente = f"{herramienta.metodo_http} {herramienta.path}"
                    if fuente not in fuentes:
                        fuentes.append(fuente)
                    ultimo_resultado_json = resultado_json
                    ultimo_nombre_tool = herramienta.nombre

                mensajes.append(
                    MensajeConversacion(role="tool", content=resultado_json, tool_call_id=id_llamada)
                )

            # Siguiente turno: el modelo observa los resultados y decide

        logger.warning("Se agoto el limite de %d turnos ReAct sin respuesta final", self._max_turnos)
        if ultimo_resultado_json and ultimo_nombre_tool:
            return RespuestaAgente(
                respuesta=formatear_resultado_tool(ultimo_nombre_tool, ultimo_resultado_json),
                herramientas_usadas=herramientas_usadas,
                turnos=self._max_turnos,
                camino="LLM",
                fuente=" -> ".join(fuentes) if fuentes else None,
            )
        return RespuestaAgente(
            respuesta=(
                f"Se alcanzo el limite de {self._max_turnos} pasos sin respuesta final. "
                + mensaje_fuera_de_alcance(herramientas)
            ),
            herramientas_usadas=herramientas_usadas,
            turnos=self._max_turnos,
            camino="LLM",
            fuente=" -> ".join(fuentes) if fuentes else None,
        )

    @staticmethod
    async def _resolver_con_herramienta(
        herramienta: HerramientaLlm,
        argumentos: dict[str, Any],
        ejecutor: Any,
        camino: str,
        turnos: int,
    ) -> RespuestaAgente:
        """Camino KEYWORD: una tool y respuesta armada por codigo."""
        llamada = LlamadaHerramienta(id="auto", nombre_herramienta=herramienta.nombre, argumentos=argumentos)
        resultado_json = await ejecutor.ejecutar(llamada)
        respuesta_texto = formatear_resultado_tool(herramienta.nombre, resultado_json)

        return RespuestaAgente(
            respuesta=respuesta_texto,
            herramientas_usadas=[herramienta.nombre],
            turnos=turnos,
            camino=camino,
            fuente=f"{herramienta.metodo_http} {herramienta.path}",
        )

    async def _llamar_ollama(
        self, mensajes: list[MensajeConversacion], tools_ollama: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Envia el historial de la conversacion a Ollama y devuelve la respuesta cruda."""
        payload = {
            "model": self._ollama_model,
            "messages": [m.model_dump(exclude_none=True) for m in mensajes],
            "tools": tools_ollama,
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                respuesta = await client.post(f"{self._ollama_base_url}/api/chat", json=payload)
        except httpx.ConnectError as exc:
            raise RuntimeError(f"Ollama no disponible en {self._ollama_base_url}") from exc

        respuesta.raise_for_status()
        return respuesta.json()

    @staticmethod
    def _parsear_argumentos(argumentos_crudos: Any) -> dict[str, Any]:
        """Ollama suele devolver los argumentos ya como dict, pero se soporta tambien string JSON."""
        if isinstance(argumentos_crudos, dict):
            return argumentos_crudos
        if isinstance(argumentos_crudos, str):
            try:
                return json.loads(argumentos_crudos or "{}")
            except json.JSONDecodeError:
                return {}
        return {}
