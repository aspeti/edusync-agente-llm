"""Configuracion centralizada del agente, cargada desde variables de entorno (.env)."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Variables de entorno del proyecto edusync-agente-llm.

    Todos los valores tienen un default seguro para desarrollo local, pero
    se espera que el usuario los sobreescriba en su propio archivo `.env`.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # EduSync backend
    edusync_base_url: str = "http://localhost:8080"
    edusync_admin_email: str = "sysadmin@edusync.local"
    edusync_admin_password: str = "changeme_local_dev"

    # Ollama
    # OJO: el modelo debe ser una version fijada (ej. "llama3.1:8b"), nunca
    # el tag "latest", porque "latest" puede cambiar de peso sin aviso y
    # rompe la reproducibilidad de los 4 escenarios de la demo.
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    ollama_timeout_seconds: int = 180

    # Agente
    agente_max_turnos: int = 8
    agente_log_level: str = "INFO"

    # Feature flag: apaga por completo el camino LLM (escenario 4 de la tarea).
    # Con IA_HABILITADA=false, solo el catalogo de keywords puede responder;
    # cualquier pregunta que no matchee el catalogo cae en "no se responder".
    ia_habilitada: bool = True

    # Feature flag MCP: si es true, el descubrimiento y la ejecucion de tools
    # del camino LLM/KEYWORD van por servidor MCP (stdio). Los resolutores
    # compuestos siguen usando ClienteEduSync directo.
    mcp_habilitado: bool = False


settings = Settings()
