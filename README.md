# edusync-agente-llm

Agente con **tool calling multipaso (ReAct)** para responder preguntas en lenguaje natural sobre el sistema **EduSync**. Usa [Ollama](https://ollama.com/) como proveedor local (modelo fijado `llama3.1:8b`, nunca `latest`). En el camino `LLM` el modelo puede **encadenar varias herramientas** (pensar → actuar → observar → repetir) hasta responder; el camino `KEYWORD` sigue resolviendo con plantillas de código sin llamar al modelo.

El agente es **completamente independiente** del backend Java de EduSync: no comparte código, no conoce sus entidades ni su base de datos. Se comunica con él **exclusivamente vía su API REST** (`http://localhost:8080`), y descubre dinámicamente qué "herramientas" puede usar leyendo el spec OpenAPI que EduSync expone en `GET /v3/api-docs`.

## Cómo funciona: 3 caminos posibles

Cada pregunta pasa por una cascada de decisión con 3 caminos posibles (`camino` en la respuesta):

```text
Usuario (pregunta en español)
        │
        ▼
 ¿matchea el catálogo de keywords?  (agente/catalogo_keywords.py)
        │
   sí ──┴── no
   │         │
   ▼         ▼
KEYWORD   ¿IA_HABILITADA?
(0 turnos)     │
          sí ──┴── no
          │         │
          ▼         ▼
        LLM      NINGUNO
   (Ollama elige   ("no puedo
    la herramienta,  responder eso")
    nunca redacta
    el texto)
          │
          ▼
  EjecutorTools ──► ClienteEduSync ──► EduSync REST API (http://localhost:8080)
          │
          ▼
  formateador_respuestas.py   ← el CÓDIGO arma el texto final, no el LLM
          │
          ▼
   Respuesta en español + camino + herramienta + fuente
```

1. **Camino `KEYWORD`**: `agente/catalogo_keywords.py` busca frases concretas (`lista de profesores`, `lista de cursos`, `usuarios activos`, `gestiones escolares`, …) y llama la tool de listado correspondiente **sin modelo**. No incluye tools que exigen `{id}` (asignaciones, periodos, paralelos): esas van a ReAct.
2. **Camino `LLM` (ReAct multipaso)**: si no hay match de catálogo y `IA_HABILITADA=true`, Ollama puede pedir una o más tools, recibir el resultado, pedir otra (ej. gestiones → periodos) y al final redactar en español. Tope: `AGENTE_MAX_TURNOS`. Si el modelo no escribe texto tras usar tools, se usa el formateador por código con el último resultado. Si no usa ninguna tool, mensaje de fuera de alcance.
3. **Camino `NINGUNO`**: si no hay match de catálogo y `IA_HABILITADA=false` (o EduSync no está disponible), se responde de inmediato sin tocar a Ollama.
4. **`EjecutorTools`** ejecuta cada tool contra EduSync vía **`ClienteEduSync`** (JWT automático). El camino `KEYWORD` siempre formatea con **`formateador_respuestas.py`**.

Cada respuesta (`RespuestaAgente`) incluye:

- `camino`: `"KEYWORD"`, `"LLM"` o `"NINGUNO"`.
- `herramientas_usadas` y `fuente` (ej. `GET /api/v1/usuarios`): de dónde salió el dato.
- `turnos`: cuántos turnos de modelo se gastaron (0 en `KEYWORD` y `NINGUNO`).

### MCP (opcional)

Con `MCP_HABILITADO=true`, el descubrimiento y la ejecución de tools van por un **servidor MCP** (`python -m agente.servidor_mcp`) en stdio, el agente no importa la lógica HTTP; solo habla `list_tools` / `call_tool`.

```bash
# Inspeccionar el servidor
npx @modelcontextprotocol/inspector python -m agente.servidor_mcp

# Usar el agente con MCP
# En .env: MCP_HABILITADO=true
python main.py "lista de profesores"
```

Con `MCP_HABILITADO=false` (default) el comportamiento sigue siendo OpenAPI local (`DescubridorTools` + `EjecutorTools`).

### Reglas de seguridad del descubrimiento de herramientas

Solo se exponen al LLM endpoints que sean:

- Bajo `/api/v1/**`
- **No** de autenticación (`/api/v1/auth/**`)
- **No** de administración de plataforma (`/api/v1/plataforma/**`)
- **No** los endpoints ya pensados para IA (`/api/v1/ai/**`) — son wrappers para que otro LLM los consuma directo; este agente descubre y llama al backend "normal" por su cuenta
- Seguros de leer: cualquier `GET`, o un `POST` de consulta explícita (cuyo path contenga palabras como `consultar`, `buscar`, `obtener`, `listar`)

## Estructura del proyecto

```text
edusync-agente-llm/
├── .env.example
├── .gitignore
├── README.md
├── requirements.txt
├── pytest.ini
├── main.py                       # punto de entrada — CLI y servidor FastAPI
├── config.py                     # variables de entorno (pydantic-settings)
├── agente/
│   ├── catalogo_keywords.py      # camino KEYWORD: palabras clave -> herramienta + args fijos
│   ├── cliente_edusync.py        # HTTP client hacia EduSync (JWT + REST)
│   ├── cliente_mcp.py            # cliente MCP (list_tools / call_tool)
│   ├── servidor_mcp.py           # servidor MCP stdio (tools desde OpenAPI)
│   ├── descubridor_tools.py      # lee /v3/api-docs y genera tool definitions para Ollama
│   ├── ejecutor_tools.py         # recibe una LlamadaHerramienta y llama al endpoint real
│   ├── formateador_respuestas.py # arma el texto final por código (nunca el LLM)
│   ├── resolutores_compuestos.py # multipaso en código (ej. estudiantes por curso)
│   ├── loop_agente.py            # decide el camino (KEYWORD/LLM/NINGUNO) y orquesta
│   └── modelos.py                # modelos Pydantic internos del agente
└── tests/
    ├── test_catalogo_keywords.py     # tests del catálogo de keywords
    ├── test_cliente_mcp.py           # tests de parseo MCP
    ├── test_descubridor.py           # tests del generador de tools desde OpenAPI
    ├── test_formateador_respuestas.py # tests de las plantillas de respuesta
    ├── test_resolutores_compuestos.py # tests del resolutor estudiantes/curso
    └── test_loop_agente.py           # tests del loop (KEYWORD/LLM/NINGUNO) con mocks
```

## Instalación

Requisitos previos:

- Python 3.11+
- [EduSync backend](http://localhost:8080) corriendo (Spring Boot)
- [Ollama](https://ollama.com/) corriendo con el modelo `llama3.1:8b` descargado (tag fijo, nunca `latest`):

  ```bash
  ollama pull llama3.1:8b
  ```

  Si ya tenías `llama3.1:latest` descargado, este comando no vuelve a bajar el peso (~5 GB): solo agrega el tag `8b` sobre el mismo blob que ya tenías, porque `latest` y `8b` apuntan al mismo modelo. La idea es referenciarlo siempre por una versión explícita, no por el alias mutable `latest`.

```bash
cd edusync-agente-llm

# (opcional) entorno virtual
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # macOS/Linux

pip install -r requirements.txt

cp .env.example .env
# edita .env con tus credenciales locales de EduSync
```

## Configuración (`.env`)

| Variable | Descripción | Default |
|---|---|---|
| `EDUSYNC_BASE_URL` | URL base del backend de EduSync | `http://localhost:8080` |
| `EDUSYNC_ADMIN_EMAIL` | Email para autenticar contra `POST /api/v1/auth/login` | `sysadmin@edusync.local` |
| `EDUSYNC_ADMIN_PASSWORD` | Password de esa cuenta | `changeme_local_dev` |
| `OLLAMA_BASE_URL` | URL base de Ollama | `http://localhost:11434` |
| `OLLAMA_MODEL` | Modelo a usar (versión fijada, nunca `latest`) | `llama3.1:8b` |
| `OLLAMA_TIMEOUT_SECONDS` | Timeout de las llamadas a Ollama | `120` |
| `AGENTE_MAX_TURNOS` | Máximo de turnos modelo↔herramienta antes de abortar (solo aplica al camino `LLM`) | `5` |
| `AGENTE_LOG_LEVEL` | Nivel de logging | `INFO` |
| `IA_HABILITADA` | Feature flag: si es `false`, se apaga por completo el camino `LLM`. Solo el catálogo de keywords puede responder; el resto cae en "no puedo responder eso" sin tocar a Ollama | `true` |
| `MCP_HABILITADO` | Si es `true`, tools vía servidor MCP stdio (`agente.servidor_mcp`) | `false` |

**Nunca commitees el `.env` real** (ya está en `.gitignore`).

## Uso

### 1. Levantar las dependencias

```bash
# Terminal 1: EduSync backend
cd edusync_m4/backend && mvn spring-boot:run

# Terminal 2: Ollama
ollama serve
```

### 2. Modo CLI (pruebas rápidas)

```bash
python main.py "¿Existe un usuario llamado Roberto en el sistema?"
```

La salida siempre muestra el camino, la herramienta y la fuente usados:

```text
Pregunta: Dame los usuarios activos
Camino: KEYWORD
Herramienta: get_api_v1_usuarios
Fuente: GET /api/v1/usuarios
Respuesta: Usuarios encontrados: demo (demo@mail.com), Fabian (fabian@mail.com)
(turnos de modelo usados: 0)
```

### Los 4 escenarios de la tarea

Con el catálogo de usuarios (`activo`, `rol=PROFESOR`, `rol=ADMIN`) como base, estos son los 4 escenarios probados de punta a punta contra EduSync + Ollama reales:

| # | Pregunta de ejemplo | Camino esperado | Qué demuestra |
|---|---|---|---|
| 1 | `"Dame los usuarios activos"` / `"Lista de profesores"` | `KEYWORD` | El catálogo de palabras clave resuelve sin gastar turnos de modelo. |
| 2 | `"¿Cuántas matrículas hay este semestre en el curso de matemáticas?"` | `LLM` → fuera de alcance | Cursos/matrículas no tienen herramienta disponible; el modelo elige **no** llamar a ninguna, y el código responde con la lista de lo que sí puede hacer (nunca inventa una respuesta). |
| 3 | `"¿Existe un usuario llamado Fabian en el sistema?"` / `"periodos abiertos gestión 2026"` | `LLM` ReAct | Multipaso: el modelo encadena tools (usuarios; o gestiones → periodos) y responde con los datos. |
| 4 | Cualquier pregunta fuera del catálogo, con `IA_HABILITADA=false` | `NINGUNO` | Con la IA apagada, ni se intenta llamar a Ollama: se responde de inmediato que no se puede resolver, listando las herramientas disponibles. El catálogo (camino `KEYWORD`) sigue funcionando igual. |

Para probar el escenario 4 manualmente:

```bash
# PowerShell
$env:IA_HABILITADA="false"; python main.py "¿Existe un usuario llamado Fabian en el sistema?"; Remove-Item Env:\IA_HABILITADA
```

### 3. Modo servidor FastAPI

```bash
uvicorn main:app --reload --port 8090
```

Probar desde otra terminal:

```bash
curl -X POST http://localhost:8090/consultar \
     -H "Content-Type: application/json" \
     -d '{"pregunta": "¿Qué usuarios activos hay en el tenant?"}'
```

Ver qué herramientas descubrió el agente desde el Swagger de EduSync (útil para debug):

```bash
curl http://localhost:8090/herramientas
```

## Tests

Los tests **no** requieren EduSync ni Ollama corriendo: todo se mockea.

```bash
pytest
```

## Manejo de errores

- Si **EduSync no está corriendo**, el agente falla con un mensaje claro (`camino="NINGUNO"`):
  `No se pudo conectar con EduSync: ...`
- Si el **JWT expira**, `ClienteEduSync` reautentica automáticamente una vez y reintenta la llamada.
- Si el modelo pide una **herramienta desconocida**, se le informa el error y se le da otra oportunidad de elegir (hasta `AGENTE_MAX_TURNOS`).
- Si el modelo **no elige ninguna herramienta** (pregunta fuera de alcance), se devuelve el mensaje de "no puedo responder eso" con la lista de lo que sí se puede responder — nunca se inventa una respuesta.
- Si se agota `AGENTE_MAX_TURNOS` sin una herramienta válida, se devuelve el mismo mensaje de fuera de alcance (nunca una excepción).
- Con `IA_HABILITADA=false`, cualquier pregunta sin match de catálogo se resuelve de inmediato como fuera de alcance, sin intentar contactar a Ollama.

## Notas de seguridad

- El JWT y los passwords **nunca** se loguean.
- Los cuerpos completos de respuestas con datos de usuario tampoco se loguean; solo se registran el camino, el nombre de herramienta y el turno actual.
- No se usa LangChain ni ningún framework de agentes: el loop de tool calling está implementado directamente con `httpx` y la API nativa de Ollama (`/api/chat`).
- El LLM **nunca** redacta el texto que ve el usuario final: esa responsabilidad es siempre del código (`agente/formateador_respuestas.py`), lo que hace que las respuestas sean deterministas y auditables incluso cuando se usa el camino `LLM`.
