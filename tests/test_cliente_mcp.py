"""Tests unitarios del cliente MCP (parseo de schemas / descripciones)."""
from agente.cliente_mcp import _parametros_desde_schema, _parsear_descripcion


def test_parsear_descripcion_http():
    metodo, path, desc = _parsear_descripcion(
        "[GET /api/v1/profesores] Listar profesores del tenant"
    )
    assert metodo == "GET"
    assert path == "/api/v1/profesores"
    assert "Listar profesores" in desc


def test_parsear_descripcion_sin_prefijo():
    metodo, path, desc = _parsear_descripcion("algo sin prefijo")
    assert metodo == "MCP"
    assert desc == "algo sin prefijo"


def test_parametros_desde_schema():
    schema = {
        "type": "object",
        "properties": {
            "q": {"type": "string", "description": "busqueda"},
            "activo": {"type": "boolean"},
        },
        "required": ["q"],
    }
    params = _parametros_desde_schema(schema)
    assert len(params) == 2
    por_nombre = {p.nombre: p for p in params}
    assert por_nombre["q"].requerido is True
    assert por_nombre["activo"].requerido is False
    assert por_nombre["activo"].tipo == "boolean"
