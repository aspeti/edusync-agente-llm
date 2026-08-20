"""Tests unitarios del formateador de respuestas (la respuesta la arma el codigo, no el LLM)."""
import json

from agente.formateador_respuestas import formatear_resultado_tool, mensaje_fuera_de_alcance
from agente.modelos import HerramientaLlm


def test_formatea_usuarios_encontrados():
    resultado_json = json.dumps(
        {"content": [{"nombreCompleto": "Roberto Diaz", "email": "roberto@edusync.local"}]}
    )
    texto = formatear_resultado_tool("get_api_v1_usuarios", resultado_json)
    assert "Roberto Diaz" in texto
    assert "roberto@edusync.local" in texto


def test_formatea_lista_vacia_de_usuarios():
    resultado_json = json.dumps({"content": []})
    texto = formatear_resultado_tool("get_api_v1_usuarios", resultado_json)
    assert "No se encontraron usuarios" in texto


def test_formatea_error_de_la_herramienta():
    resultado_json = json.dumps({"error": "EduSync no disponible"})
    texto = formatear_resultado_tool("get_api_v1_usuarios", resultado_json)
    assert "No se pudo completar la consulta" in texto
    assert "EduSync no disponible" in texto


def test_formatea_json_invalido():
    texto = formatear_resultado_tool("get_api_v1_usuarios", "esto no es json")
    assert "no se pudo interpretar" in texto.lower()


def test_mensaje_fuera_de_alcance_sin_herramientas():
    texto = mensaje_fuera_de_alcance([])
    assert "no tengo ninguna herramienta" in texto.lower()


def test_mensaje_fuera_de_alcance_con_herramientas():
    herramientas = [
        HerramientaLlm(
            nombre="get_api_v1_usuarios",
            descripcion="Lista los usuarios del tenant",
            parametros=[],
            metodo_http="GET",
            path="/api/v1/usuarios",
        )
    ]
    texto = mensaje_fuera_de_alcance(herramientas)
    assert "no puedo responder" in texto.lower()
    assert "GET /api/v1/usuarios" in texto
