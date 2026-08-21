"""Tests del resolutor compuesto estudiantes por curso/paralelo."""
from agente.resolutores_compuestos import detectar_estudiantes_por_curso_paralelo


def test_detecta_lista_estudiantes_curso_paralelo():
    det = detectar_estudiantes_por_curso_paralelo(
        "muestra la lista de estudiantes del curso 1ro de Secundaria A"
    )
    assert det == ("1ro de Secundaria", "A")


def test_detecta_con_palabra_paralelo():
    det = detectar_estudiantes_por_curso_paralelo(
        "estudiantes del curso 2do de Primaria paralelo B"
    )
    assert det == ("2do de Primaria", "B")


def test_no_detecta_lista_global():
    assert detectar_estudiantes_por_curso_paralelo("lista de estudiantes") is None
    assert detectar_estudiantes_por_curso_paralelo("lista de cursos") is None
