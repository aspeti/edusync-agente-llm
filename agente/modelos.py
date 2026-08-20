"""Modelos Pydantic internos del agente.

Estos modelos son el contrato entre las distintas capas: descubrimiento de
herramientas (OpenAPI -> HerramientaLlm), ejecucion (LlamadaHerramienta) y el
loop de conversacion con Ollama (MensajeConversacion, RespuestaAgente).
"""
from typing import Any

from pydantic import BaseModel


class ParametroHerramienta(BaseModel):
    """Un parametro (de query o de body) que una herramienta acepta."""

    nombre: str
    tipo: str  # "string" | "integer" | "boolean" | "array" | "object"
    descripcion: str
    requerido: bool


class HerramientaLlm(BaseModel):
    """Una herramienta invocable por el LLM, derivada de un endpoint REST de EduSync."""

    nombre: str  # metodo_HTTP + ruta normalizada, ej: "post_api_v1_ai_chat"
    descripcion: str  # viene del campo "summary" del spec OpenAPI
    parametros: list[ParametroHerramienta]
    metodo_http: str  # "GET" | "POST" | "PUT" | "DELETE"
    path: str  # ej: "/api/v1/ai/consultar-usuario"


class LlamadaHerramienta(BaseModel):
    """Una peticion del LLM para invocar una herramienta con ciertos argumentos."""

    id: str
    nombre_herramienta: str
    argumentos: dict[str, Any]


class MensajeConversacion(BaseModel):
    """Un mensaje del historial de conversacion, en formato compatible con Ollama."""

    role: str  # "system" | "user" | "assistant" | "tool"
    content: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[dict] | None = None  # formato nativo Ollama


class RespuestaAgente(BaseModel):
    """El resultado final que el agente devuelve al caller (CLI o API)."""

    respuesta: str
    herramientas_usadas: list[str]
    turnos: int
    camino: str  # "KEYWORD" | "LLM" | "NINGUNO" -- que decidio que herramienta usar
    fuente: str | None = None  # ej: "GET /api/v1/usuarios" -- de donde salio el dato
