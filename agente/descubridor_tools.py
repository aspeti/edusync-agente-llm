"""Genera herramientas para el LLM a partir del spec OpenAPI de EduSync.

Regla de seguridad del agente: solo se exponen como herramientas los
endpoints "normales" del backend bajo `/api/v1/**` que sean de lectura
segura (GET) o consultas explicitas via POST (ej. `/api/v1/usuarios/buscar`).
Se excluyen siempre los endpoints de autenticacion, de administracion de
plataforma, y los endpoints `/api/v1/ai/**` (esos son wrappers pensados para
que otro LLM los consuma directo; este agente no los reutiliza, descubre y
llama el backend real por su cuenta).
"""
import logging
import re
from typing import Any

from agente.cliente_edusync import ClienteEduSync
from agente.modelos import HerramientaLlm, ParametroHerramienta

logger = logging.getLogger(__name__)

_METODOS_HTTP_VALIDOS = {"get", "post", "put", "delete", "patch"}

# Palabras clave que, en la ruta de un endpoint POST, indican que es una
# consulta explicita (sin efectos secundarios) y por lo tanto es segura de
# exponer al LLM como herramienta.
_PALABRAS_CLAVE_POST_SEGURO = ("consultar", "buscar", "obtener", "listar", "search", "query")

_PREFIJOS_EXCLUIDOS = ("/api/v1/auth/", "/api/v1/plataforma/", "/api/v1/ai/")


def _normalizar_path(metodo: str, path: str) -> str:
    """Construye el nombre de herramienta a partir del metodo y el path.

    Ejemplo: GET /api/v1/usuarios/{id} -> get_api_v1_usuarios_id
    """
    sin_llaves = re.sub(r"[{}]", "", path)
    normalizado = sin_llaves.strip("/").replace("-", "_").replace("/", "_")
    normalizado = re.sub(r"[^a-zA-Z0-9_]", "_", normalizado).lower()
    return f"{metodo.lower()}_{normalizado}"


def _resolver_schema(spec: dict[str, Any], schema: dict[str, Any] | None) -> dict[str, Any]:
    """Resuelve un `$ref` de OpenAPI contra `components.schemas`. Devuelve {} si no hay schema."""
    if not schema:
        return {}
    if "$ref" in schema:
        partes = schema["$ref"].lstrip("#/").split("/")
        nodo: Any = spec
        for parte in partes:
            nodo = nodo.get(parte, {}) if isinstance(nodo, dict) else {}
        return nodo if isinstance(nodo, dict) else {}
    return schema


def _es_endpoint_permitido(path: str, metodo: str) -> bool:
    """Aplica las reglas de filtrado de seguridad del agente."""
    if not path.startswith("/api/v1/"):
        return False
    if any(path.startswith(prefijo) for prefijo in _PREFIJOS_EXCLUIDOS):
        return False

    metodo = metodo.lower()
    if metodo == "get":
        return True
    if metodo == "post":
        return any(palabra in path.lower() for palabra in _PALABRAS_CLAVE_POST_SEGURO)
    return False


class DescubridorTools:
    """Convierte el spec OpenAPI de EduSync en herramientas invocables por el LLM."""

    def __init__(self, cliente: ClienteEduSync):
        self._cliente = cliente

    async def descubrir(self) -> list[HerramientaLlm]:
        """Descarga el spec OpenAPI de EduSync y devuelve las herramientas seguras disponibles."""
        spec = await self._cliente.obtener_spec_openapi()
        return self._construir_herramientas(spec)

    def _construir_herramientas(self, spec: dict[str, Any]) -> list[HerramientaLlm]:
        herramientas: list[HerramientaLlm] = []
        paths = spec.get("paths", {})

        for path, operaciones in paths.items():
            if not isinstance(operaciones, dict):
                continue
            for metodo, operacion in operaciones.items():
                if metodo.lower() not in _METODOS_HTTP_VALIDOS or not isinstance(operacion, dict):
                    continue
                if not _es_endpoint_permitido(path, metodo):
                    continue

                herramientas.append(self._construir_herramienta(spec, path, metodo, operacion))

        logger.info("Herramientas descubiertas desde EduSync: %d", len(herramientas))
        return herramientas

    def _construir_herramienta(
        self, spec: dict[str, Any], path: str, metodo: str, operacion: dict[str, Any]
    ) -> HerramientaLlm:
        descripcion = operacion.get("summary") or operacion.get("operationId") or f"{metodo.upper()} {path}"
        parametros = self._extraer_parametros_query_y_path(operacion)
        parametros += self._extraer_parametros_body(spec, operacion)

        return HerramientaLlm(
            nombre=_normalizar_path(metodo, path),
            descripcion=descripcion,
            parametros=parametros,
            metodo_http=metodo.upper(),
            path=path,
        )

    def _extraer_parametros_query_y_path(self, operacion: dict[str, Any]) -> list[ParametroHerramienta]:
        parametros: list[ParametroHerramienta] = []
        for parametro in operacion.get("parameters", []) or []:
            if parametro.get("in") not in ("query", "path"):
                continue
            schema = parametro.get("schema", {}) or {}
            descripcion = parametro.get("description", "") or ""
            # Ayuda al LLM: los {id} de path son UUIDs de respuestas previas, no anios/nombres.
            if parametro.get("in") == "path" and parametro.get("name") == "id":
                aviso = "UUID obtenido de una listado/detalle previo; nunca un anio ni un nombre."
                descripcion = f"{descripcion} {aviso}".strip() if descripcion else aviso
            if parametro.get("name") == "q" and not descripcion:
                descripcion = "Texto de busqueda (nombre, anio, etc.)."
            parametros.append(
                ParametroHerramienta(
                    nombre=parametro["name"],
                    tipo=schema.get("type", "string"),
                    descripcion=descripcion,
                    requerido=bool(parametro.get("required", False)),
                )
            )
        return parametros

    def _extraer_parametros_body(self, spec: dict[str, Any], operacion: dict[str, Any]) -> list[ParametroHerramienta]:
        request_body = operacion.get("requestBody", {}) or {}
        contenido = request_body.get("content", {}) or {}
        schema_json = contenido.get("application/json", {}).get("schema", {})
        schema = _resolver_schema(spec, schema_json)

        propiedades = schema.get("properties", {}) or {}
        requeridos = set(schema.get("required", []) or [])

        parametros: list[ParametroHerramienta] = []
        for nombre, prop_schema in propiedades.items():
            prop_resuelta = _resolver_schema(spec, prop_schema) if "$ref" in (prop_schema or {}) else prop_schema
            parametros.append(
                ParametroHerramienta(
                    nombre=nombre,
                    tipo=(prop_resuelta or {}).get("type", "string"),
                    descripcion=(prop_resuelta or {}).get("description", ""),
                    requerido=nombre in requeridos,
                )
            )
        return parametros

    @staticmethod
    def a_formato_ollama(herramientas: list[HerramientaLlm]) -> list[dict[str, Any]]:
        """Serializa las herramientas al formato `tools` esperado por la API de Ollama."""
        return [
            {
                "type": "function",
                "function": {
                    "name": herramienta.nombre,
                    "description": herramienta.descripcion,
                    "parameters": {
                        "type": "object",
                        "properties": {
                            param.nombre: {"type": param.tipo, "description": param.descripcion}
                            for param in herramienta.parametros
                        },
                        "required": [p.nombre for p in herramienta.parametros if p.requerido],
                    },
                },
            }
            for herramienta in herramientas
        ]
