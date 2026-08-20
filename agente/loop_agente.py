"""Orquestador del agente: decide el CAMINO (KEYWORD o LLM) y ejecuta la herramienta.

Regla central de la tarea: el LLM, cuando se usa, SOLO elige que herramienta
llamar. La respuesta que ve el usuario siempre la construye el codigo
(`formateador_respuestas`), nunca el modelo. Esto permite que, con la IA
apagada (`IA_HABILITADA=false`), las preguntas del catalogo sigan
respondiendo exactamente igual.

Los 3 caminos posibles:
- KEYWORD: la pregunta matchea el catalogo -> se ejecuta la herramienta
  directo, sin llamar a Ollama.
- LLM: no hay match de catalogo pero la IA esta habilitada -> se le pregunta
  al modelo que herramienta usar (nunca que redacte la respuesta).
- NINGUNO: no hay match de catalogo y la IA esta apagada, o ninguna
  herramienta aplica -> se devuelve un mensaje de "no se" controlado.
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

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "Eres el selector de herramientas de EduSync, una plataforma educativa SaaS multitenancy.\n"
    "Tu unico trabajo es decidir que herramienta llamar para responder la pregunta del usuario.\n"
    "NUNCA redactes una respuesta en texto: el codigo se encarga de eso.\n"
    "Cada herramienta solo sirve para lo que dice literalmente su descripcion.\n"
    "Si la pregunta trata sobre un tema que ninguna herramienta cubre "
    "(por ejemplo cursos, materias, matriculas, notas o calificaciones, "
    "cuando la unica herramienta disponible es sobre usuarios), "
    "NO llames a ninguna herramienta. Nunca fuerces una herramienta que no aplica "
    "solo porque es la unica disponible."
)


class LoopAgente:
    """Decide el camino (KEYWORD/LLM/NINGUNO) y ejecuta la herramienta correspondiente."""

    def __init__(
        self,
        cliente_edusync: ClienteEduSync,
        ollama_base_url: str,
        ollama_model: str,
        max_turnos: int = 5,
        timeout_seconds: float = 120.0,
        ia_habilitada: bool = True,
    ):
        self._cliente_edusync = cliente_edusync
        self._ollama_base_url = ollama_base_url.rstrip("/")
        self._ollama_model = ollama_model
        self._max_turnos = max_turnos
        self._timeout_seconds = timeout_seconds
        self._ia_habilitada = ia_habilitada

    async def consultar(self, pregunta: str) -> RespuestaAgente:
        """Responde una pregunta en lenguaje natural, mostrando siempre el camino usado.

        Nunca lanza excepciones al caller: cualquier fallo (EduSync caido,
        Ollama caido, limite de turnos) se traduce en una `RespuestaAgente`
        con un mensaje de error claro y `camino="NINGUNO"`.
        """
        try:
            herramientas = await DescubridorTools(self._cliente_edusync).descubrir()
        except Exception as exc:  # noqa: BLE001 - se traduce a respuesta controlada
            logger.error("No se pudieron descubrir herramientas de EduSync: %s", exc)
            return RespuestaAgente(
                respuesta=f"No se pudo conectar con EduSync: {exc}",
                herramientas_usadas=[],
                turnos=0,
                camino="NINGUNO",
                fuente=None,
            )

        mapa_herramientas = {h.nombre: h for h in herramientas}
        ejecutor = EjecutorTools(self._cliente_edusync, herramientas)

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

        # --- Camino LLM: el modelo SOLO elige la herramienta ---
        return await self._resolver_con_llm(pregunta, herramientas, mapa_herramientas, ejecutor)

    async def _resolver_con_llm(
        self,
        pregunta: str,
        herramientas: list[HerramientaLlm],
        mapa_herramientas: dict[str, HerramientaLlm],
        ejecutor: EjecutorTools,
    ) -> RespuestaAgente:
        tools_ollama = DescubridorTools.a_formato_ollama(herramientas)
        mensajes: list[MensajeConversacion] = [
            MensajeConversacion(role="system", content=SYSTEM_PROMPT),
            MensajeConversacion(role="user", content=pregunta),
        ]

        for turno in range(1, self._max_turnos + 1):
            try:
                data = await self._llamar_ollama(mensajes, tools_ollama)
            except Exception as exc:  # noqa: BLE001 - se traduce a respuesta controlada
                logger.error("Fallo la llamada a Ollama en el turno %d: %s", turno, exc)
                return RespuestaAgente(
                    respuesta=f"Error al comunicarse con el modelo local: {exc}",
                    herramientas_usadas=[],
                    turnos=turno,
                    camino="LLM",
                    fuente=None,
                )

            mensaje_modelo = data.get("message", {}) or {}
            tool_calls = mensaje_modelo.get("tool_calls") or []

            logger.info("Turno %d/%d (camino LLM) - herramientas_pedidas=%d", turno, self._max_turnos, len(tool_calls))

            if not tool_calls:
                return RespuestaAgente(
                    respuesta=mensaje_fuera_de_alcance(herramientas),
                    herramientas_usadas=[],
                    turnos=turno,
                    camino="LLM",
                    fuente=None,
                )

            primera_llamada = tool_calls[0]
            funcion = primera_llamada.get("function", {}) or {}
            nombre_tool = funcion.get("name", "")
            herramienta = mapa_herramientas.get(nombre_tool)

            if herramienta is None:
                logger.info("El modelo pidio una herramienta desconocida: %s (turno %d)", nombre_tool, turno)
                id_llamada = primera_llamada.get("id") or f"{nombre_tool}_{turno}"
                mensajes.append(
                    MensajeConversacion(role="assistant", content=mensaje_modelo.get("content"), tool_calls=tool_calls)
                )
                mensajes.append(
                    MensajeConversacion(
                        role="tool",
                        content=json.dumps({"error": "herramienta no disponible"}, ensure_ascii=False),
                        tool_call_id=id_llamada,
                    )
                )
                continue

            argumentos = self._parsear_argumentos(funcion.get("arguments", {}))
            logger.info("Camino LLM - herramienta=%s (turno %d)", herramienta.nombre, turno)
            return await self._resolver_con_herramienta(herramienta, argumentos, ejecutor, camino="LLM", turnos=turno)

        logger.warning("Se agoto el limite de %d turnos sin que el modelo eligiera una herramienta valida", self._max_turnos)
        return RespuestaAgente(
            respuesta=mensaje_fuera_de_alcance(herramientas),
            herramientas_usadas=[],
            turnos=self._max_turnos,
            camino="LLM",
            fuente=None,
        )

    @staticmethod
    async def _resolver_con_herramienta(
        herramienta: HerramientaLlm,
        argumentos: dict[str, Any],
        ejecutor: EjecutorTools,
        camino: str,
        turnos: int,
    ) -> RespuestaAgente:
        """Ejecuta la herramienta y arma la respuesta final con codigo (nunca con el LLM)."""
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
