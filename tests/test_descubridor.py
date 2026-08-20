"""Tests unitarios de DescubridorTools, usando un spec OpenAPI hardcodeado (sin llamar a EduSync real)."""
import pytest

from agente.descubridor_tools import DescubridorTools

SPEC_EJEMPLO = {
    "paths": {
        "/api/v1/auth/login": {
            "post": {"summary": "Inicia sesion", "requestBody": {}},
        },
        "/api/v1/usuarios": {
            "get": {"summary": "Lista los usuarios del tenant", "parameters": []},
        },
        "/api/v1/plataforma/tenants": {
            "get": {"summary": "Lista todos los tenants de la plataforma", "parameters": []},
        },
        "/api/v1/pedidos": {
            "post": {"summary": "Crea un nuevo pedido", "requestBody": {}},
        },
        "/api/v1/usuarios/consultar": {
            "post": {
                "summary": "Consulta un usuario por nombre",
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/ConsultarUsuarioRequest"}
                        }
                    }
                },
            }
        },
        "/api/v1/ai/consultar-usuario": {
            "post": {
                "summary": "Wrapper de IA para consultar un usuario (no debe exponerse al agente)",
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/ConsultarUsuarioRequest"}
                        }
                    }
                },
            }
        },
        "/api/v1/ai/chat": {
            "post": {"summary": "Wrapper de IA de chat (no debe exponerse al agente)", "requestBody": {}},
        },
    },
    "components": {
        "schemas": {
            "ConsultarUsuarioRequest": {
                "type": "object",
                "required": ["nombre"],
                "properties": {
                    "nombre": {"type": "string", "description": "Nombre a buscar"},
                    "activo": {"type": "boolean", "description": "Filtrar solo usuarios activos"},
                },
            }
        }
    },
}


class ClienteEduSyncFalso:
    """Doble de ClienteEduSync: devuelve un spec OpenAPI hardcodeado, sin hacer llamadas HTTP."""

    async def obtener_spec_openapi(self) -> dict:
        return SPEC_EJEMPLO


@pytest.fixture
def descubridor() -> DescubridorTools:
    return DescubridorTools(ClienteEduSyncFalso())


async def test_filtra_endpoints_auth(descubridor: DescubridorTools):
    herramientas = await descubridor.descubrir()
    nombres = [h.nombre for h in herramientas]

    assert not any("auth" in nombre for nombre in nombres)
    assert not any("plataforma" in nombre for nombre in nombres)
    # POST sin palabra clave de consulta explicita (ej. "crear pedido") tambien se excluye
    assert not any(nombre.startswith("post_api_v1_pedidos") for nombre in nombres)


async def test_filtra_endpoints_ai(descubridor: DescubridorTools):
    """Los endpoints /api/v1/ai/** son wrappers para otro LLM: el agente no debe reutilizarlos."""
    herramientas = await descubridor.descubrir()
    nombres = [h.nombre for h in herramientas]

    assert not any("_ai_" in nombre for nombre in nombres)
    assert "post_api_v1_ai_consultar_usuario" not in nombres
    assert "post_api_v1_ai_chat" not in nombres


async def test_nombre_herramienta_normalizado(descubridor: DescubridorTools):
    herramientas = await descubridor.descubrir()
    nombres = [h.nombre for h in herramientas]

    assert "get_api_v1_usuarios" in nombres
    assert "post_api_v1_usuarios_consultar" in nombres


async def test_parametros_extraidos_de_schema(descubridor: DescubridorTools):
    herramientas = await descubridor.descubrir()
    por_nombre = {h.nombre: h for h in herramientas}

    herramienta = por_nombre["post_api_v1_usuarios_consultar"]
    parametros_por_nombre = {p.nombre: p for p in herramienta.parametros}

    assert parametros_por_nombre["nombre"].requerido is True
    assert parametros_por_nombre["nombre"].tipo == "string"

    assert parametros_por_nombre["activo"].requerido is False
    assert parametros_por_nombre["activo"].tipo == "boolean"
