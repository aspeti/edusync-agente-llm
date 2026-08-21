"""Tests del catalogo de keywords alineado a tools descubiertas."""
from agente.catalogo_keywords import buscar_en_catalogo, herramientas_del_catalogo


def test_herramientas_del_catalogo_conocidas():
    nombres = herramientas_del_catalogo()
    assert "get_api_v1_usuarios" in nombres
    assert "get_api_v1_profesores" in nombres
    assert "get_api_v1_cursos" in nombres
    assert "get_api_v1_materias" in nombres
    assert "get_api_v1_materias_mias" in nombres
    assert "get_api_v1_estudiantes" in nombres
    assert "get_api_v1_gestiones_escolares" in nombres
    assert "get_api_v1_materias_profesores_disponibles" in nombres
    # Tools con {id} no deben estar en el catalogo
    assert "get_api_v1_profesores_id_asignaciones" not in nombres
    assert "get_api_v1_gestiones_escolares_id_periodos" not in nombres


def test_matchea_usuarios_activos():
    entrada = buscar_en_catalogo("Dame los usuarios activos")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_usuarios"
    assert entrada.argumentos == {"activo": True}


def test_matchea_usuarios_inactivos():
    entrada = buscar_en_catalogo("¿Cuales usuarios estan inactivos?")
    assert entrada is not None
    assert entrada.argumentos == {"activo": False}


def test_matchea_lista_de_profesores_usa_api_profesores():
    entrada = buscar_en_catalogo("Lista de profesores del tenant")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_profesores"
    assert entrada.argumentos == {}


def test_matchea_profesores_activos():
    entrada = buscar_en_catalogo("profesores activos")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_profesores"
    assert entrada.argumentos == {"activo": True}


def test_matchea_profesores_disponibles():
    entrada = buscar_en_catalogo("catalogo de profesores disponibles")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_materias_profesores_disponibles"


def test_matchea_admin():
    entrada = buscar_en_catalogo("¿Quien es administrador?")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_usuarios"
    assert entrada.argumentos == {"rol": "ADMIN"}


def test_matchea_lista_cursos():
    entrada = buscar_en_catalogo("lista de cursos")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_cursos"


def test_matchea_lista_materias():
    entrada = buscar_en_catalogo("listar materias")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_materias"


def test_matchea_mis_materias():
    entrada = buscar_en_catalogo("mis materias")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_materias_mias"


def test_matchea_estudiantes():
    entrada = buscar_en_catalogo("mostrar estudiantes")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_estudiantes"


def test_matchea_gestiones_escolares():
    entrada = buscar_en_catalogo("gestiones escolares")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_gestiones_escolares"


def test_es_insensible_a_mayusculas():
    entrada = buscar_en_catalogo("USUARIOS ACTIVOS")
    assert entrada is not None
    assert entrada.argumentos == {"activo": True}


def test_no_roba_lista_estudiantes_filtrada_por_curso():
    """'lista de estudiantes del curso X' NO debe ir a KEYWORD (listado total)."""
    assert (
        buscar_en_catalogo("muestra la lista de estudiantes del curso 1ro de Secundaria A")
        is None
    )


def test_lista_estudiantes_sin_filtro_sigue_keyword():
    entrada = buscar_en_catalogo("lista de estudiantes")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_estudiantes"


def test_gestiones_escolares_sigue_keyword():
    """No bloquear listados validos solo por contener 'gestiones'."""
    entrada = buscar_en_catalogo("gestiones escolares")
    assert entrada is not None
    assert entrada.nombre_herramienta == "get_api_v1_gestiones_escolares"


def test_profesor_suelto_sin_frase_de_lista_no_matchea():
    assert buscar_en_catalogo("el profesor Fabian") is None


def test_no_matchea_fuera_de_catalogo():
    assert buscar_en_catalogo("¿Cuantas matriculas hay este semestre?") is None
    assert buscar_en_catalogo("Hola, como estas?") is None
