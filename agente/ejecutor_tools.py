"""Ejecuta las llamadas a herramientas que el LLM solicita, contra EduSync real."""
import json
import logging
from typing import Any

from agente.cliente_edusync import ClienteEduSync
from agente.modelos import HerramientaLlm, LlamadaHerramienta

logger = logging.getLogger(__name__)

_METODOS_CON_BODY = {"POST", "PUT", "PATCH"}


class EjecutorTools:
    """Traduce una `LlamadaHerramienta` del LLM en una peticion HTTP real a EduSync."""

    def __init__(self, cliente: ClienteEduSync, herramientas: list[HerramientaLlm]):
        self._cliente = cliente
        self._mapa_herramientas: dict[str, HerramientaLlm] = {h.nombre: h for h in herramientas}

    async def ejecutar(self, llamada: LlamadaHerramienta) -> str:
        """Ejecuta la herramienta solicitada y devuelve el resultado serializado como JSON string.

        Nunca propaga excepciones: cualquier error (herramienta desconocida,
        fallo HTTP, EduSync caido) se devuelve como `{"error": "..."}` para
        que el loop del agente pueda recuperarse y seguir la conversacion.
        """
        herramienta = self._mapa_herramientas.get(llamada.nombre_herramienta)
        if herramienta is None:
            logger.info("Herramienta desconocida solicitada por el LLM: %s", llamada.nombre_herramienta)
            return json.dumps({"error": "herramienta no disponible"}, ensure_ascii=False)

        path, argumentos_restantes = self._sustituir_parametros_de_path(herramienta, llamada.argumentos)
        nombres_validos = {p.nombre for p in herramienta.parametros}
        # Solo envia args que existen en el schema OpenAPI (el LLM a veces inventa 'anio', etc.)
        argumentos_filtrados = {k: v for k, v in argumentos_restantes.items() if k in nombres_validos}
        ignorados = set(argumentos_restantes) - set(argumentos_filtrados)
        if ignorados:
            logger.info("Argumentos ignorados (no estan en el schema): %s", sorted(ignorados))
        body, params = self._separar_body_y_query(herramienta.metodo_http, argumentos_filtrados)

        logger.info("Ejecutando herramienta: %s", herramienta.nombre)
        try:
            resultado = await self._cliente.llamar_endpoint(
                herramienta.metodo_http, path, body=body, params=params
            )
        except Exception as exc:  # noqa: BLE001 - se convierte en error controlado a proposito
            logger.info("Fallo al ejecutar la herramienta %s", herramienta.nombre)
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

        return json.dumps(resultado, ensure_ascii=False)

    @staticmethod
    def _sustituir_parametros_de_path(
        herramienta: HerramientaLlm, argumentos: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        """Reemplaza los `{param}` del path con los argumentos correspondientes.

        Devuelve el path ya resuelto y los argumentos restantes (sin los que
        ya se usaron para el path), para que luego se repartan entre body/query.
        """
        path = herramienta.path
        restantes = dict(argumentos)
        for nombre, valor in argumentos.items():
            marcador = "{" + nombre + "}"
            if marcador in path:
                path = path.replace(marcador, str(valor))
                restantes.pop(nombre, None)
        return path, restantes

    @staticmethod
    def _separar_body_y_query(
        metodo_http: str, argumentos: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Segun el metodo HTTP, los argumentos restantes van como body o como query params."""
        if not argumentos:
            return None, None
        if metodo_http.upper() in _METODOS_CON_BODY:
            return argumentos, None
        return None, argumentos
