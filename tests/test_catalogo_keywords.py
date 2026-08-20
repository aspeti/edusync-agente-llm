"""Tests unitarios del catalogo de palabras clave (camino KEYWORD)."""
from agente.catalogo_keywords import buscar_en_catalogo


def test_matchea_activos():
    entrada = buscar_en_catalogo("Dame los usuarios activos")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_usuarios"
    assert entrada.argumentos == {"activo": True}


def test_matchea_inactivos():
    entrada = buscar_en_catalogo("¿Cuales usuarios estan inactivos?")
    assert entrada is not None
    assert entrada.argumentos == {"activo": False}


def test_matchea_profesor():
    entrada = buscar_en_catalogo("Lista de profesores del tenant")
    assert entrada is not None
    assert entrada.argumentos == {"rol": "PROFESOR"}


def test_matchea_admin():
    entrada = buscar_en_catalogo("¿Quien es administrador?")
    assert entrada is not None
    assert entrada.argumentos == {"rol": "ADMIN"}


def test_es_insensible_a_mayusculas():
    entrada = buscar_en_catalogo("USUARIOS ACTIVOS")
    assert entrada is not None
    assert entrada.argumentos == {"activo": True}


def test_no_matchea_fuera_de_catalogo():
    assert buscar_en_catalogo("¿Cuantas matriculas hay este semestre?") is None
    assert buscar_en_catalogo("Hola, como estas?") is None
