# Informe técnico — `edusync-agente-llm`

**Qué hace el proyecto, y catálogo detallado de las herramientas (tools) que tiene implementadas**

| Campo | Valor |
|-------|-------|
| Fecha del informe | 21/08/2026 |
| Repositorio revisado | `EduSync_LLM/edusync-agente-llm` (Python) + backend real de `edusync_m4` contra el que descubre tools |
| Relación entre ambos | Cliente externo del backend de `edusync_m4` (Spring Boot); no comparte código ni base de datos, solo HTTP |

---

## 1. Qué es, en una frase

Un agente conversacional en español que responde preguntas sobre los datos de EduSync sin que quien pregunta conozca la API REST: descubre en tiempo de ejecución qué endpoints existen (leyendo `GET /v3/api-docs` del backend), los convierte en herramientas invocables por un modelo de lenguaje local (Ollama, `llama3.1:8b`), y deja que el código — nunca el modelo — redacte la respuesta final. No usa LangChain: el bucle de tool-calling está escrito a mano sobre `httpx` y la API nativa `/api/chat` de Ollama.

---

## 2. Catálogo de herramientas implementadas

Esto es lo central del proyecto y lo que este informe detalla primero. Las herramientas **no están escritas a mano**: `agente/descubridor_tools.py` las genera leyendo el spec OpenAPI real del backend y aplicando un filtro de seguridad (ver §3). Verificando el backend de `edusync_m4` tal como está hoy, el filtro deja pasar exactamente **23 herramientas**, todas de **solo lectura** (`GET`) — ninguna escritura (`POST`/`PUT`/`PATCH`/`DELETE`) pasa el filtro, ni siquiera las que ya existen en el backend (crear curso, registrar calificaciones, cambiar estado de un periodo, etc. — ver §5).

De esas 23, solo **8** son alcanzables por el camino `KEYWORD` (catálogo de frases fijas, sin gastar turnos de modelo) porque son las únicas que no exigen un `{id}` en la ruta; las otras **15** solo son alcanzables por el camino `LLM` (ReAct multipaso), porque el modelo necesita primero obtener un UUID de una llamada anterior antes de poder usarlas.

### 2.1 Usuarios y Profesores (identidad de personas)

| Herramienta | Método y ruta | Parámetros | Qué devuelve | Camino |
|---|---|---|---|---|
| `get_api_v1_usuarios` | `GET /api/v1/usuarios` | `q` (nombre o email, contiene), `activo` (bool), `rol`, `page`, `size` | Página de usuarios del tenant (`ADMIN` incluido) | **KEYWORD** |
| `get_api_v1_profesores` | `GET /api/v1/profesores` | `q` (nombre o email), `activo` (bool), `page`, `size` | Página de usuarios con rol `PROFESOR` | **KEYWORD** |
| `get_api_v1_profesores_id` | `GET /api/v1/profesores/{id}` | `id` (UUID) | Un profesor por id (404 si no existe o no tiene el rol) | LLM (necesita id) |
| `get_api_v1_profesores_id_asignaciones` | `GET /api/v1/profesores/{id}/asignaciones` | `id` (UUID) | Lista enriquecida de Materia/Curso/Paralelo asignados a ese profesor | LLM (necesita id) |

### 2.2 Gestión Escolar, Periodos y Secciones de Evaluación

| Herramienta | Método y ruta | Parámetros | Qué devuelve | Camino |
|---|---|---|---|---|
| `get_api_v1_gestiones_escolares` | `GET /api/v1/gestiones-escolares` | `q` (nombre), `estado`, `page`, `size` | Página de Gestiones Escolares del tenant | **KEYWORD** |
| `get_api_v1_gestiones_escolares_id` | `GET /api/v1/gestiones-escolares/{id}` | `id` (UUID) | Una Gestión Escolar por id | LLM (necesita id) |
| `get_api_v1_gestiones_escolares_id_periodos` | `GET /api/v1/gestiones-escolares/{id}/periodos` | `id` (UUID) | Periodos de evaluación de esa gestión, sin paginar, ordenados | LLM (necesita id) |
| `get_api_v1_gestiones_escolares_id_secciones` | `GET /api/v1/gestiones-escolares/{id}/secciones` | `id` (UUID) | Secciones de evaluación de esa gestión, sin paginar, ordenadas | LLM (necesita id) |

### 2.3 Cursos y Paralelos

| Herramienta | Método y ruta | Parámetros | Qué devuelve | Camino |
|---|---|---|---|---|
| `get_api_v1_cursos` | `GET /api/v1/cursos` | `q` (nombre), `page`, `size` | Página de Cursos del tenant | **KEYWORD** |
| `get_api_v1_cursos_id_paralelos` | `GET /api/v1/cursos/{id}/paralelos` | `id` (UUID) | Paralelos de un Curso | LLM (necesita id) |

### 2.4 Materias y sus asignaciones

| Herramienta | Método y ruta | Parámetros | Qué devuelve | Camino |
|---|---|---|---|---|
| `get_api_v1_materias` | `GET /api/v1/materias` | `q` (nombre), `page`, `size` | Página de Materias del tenant | **KEYWORD** |
| `get_api_v1_materias_profesores_disponibles` | `GET /api/v1/materias/profesores-disponibles` | — | Catálogo de profesores activos del tenant (para asignar a una materia) | **KEYWORD** |
| `get_api_v1_materias_mias` | `GET /api/v1/materias/mias` | — | Materias asignadas al usuario autenticado (si es `PROFESOR`) | **KEYWORD** |
| `get_api_v1_materias_id` | `GET /api/v1/materias/{id}` | `id` (UUID) | Una Materia por id | LLM (necesita id) |
| `get_api_v1_materias_id_evaluaciones` | `GET /api/v1/materias/{id}/evaluaciones` | `id` (UUID), `periodoId` (opcional) | Evaluaciones de una Materia (incluye anuladas) | LLM (necesita id) |
| `get_api_v1_materias_id_asignaciones_curso` | `GET /api/v1/materias/{id}/asignaciones-curso` | `id` (UUID) | Curso/Paralelo asignados a esa Materia | LLM (necesita id) |
| `get_api_v1_materias_id_asignaciones_profesor` | `GET /api/v1/materias/{id}/asignaciones-profesor` | `id` (UUID) | Profesores asignados a esa Materia | LLM (necesita id) |
| `get_api_v1_materias_id_estudiantes_estudianteid_nota_provisional` | `GET /api/v1/materias/{id}/estudiantes/{estudianteId}/nota-provisional` | `id`, `estudianteId` (UUID), `periodoId` | Nota provisional de un estudiante en esa Materia/periodo | LLM (necesita 2 ids) |

### 2.5 Evaluaciones y calificaciones

| Herramienta | Método y ruta | Parámetros | Qué devuelve | Camino |
|---|---|---|---|---|
| `get_api_v1_evaluaciones_id` | `GET /api/v1/evaluaciones/{id}` | `id` (UUID) | Una Evaluación por id | LLM (necesita id) |
| `get_api_v1_evaluaciones_id_calificaciones` | `GET /api/v1/evaluaciones/{id}/calificaciones` | `id` (UUID) | Nómina + calificaciones registradas de esa evaluación | LLM (necesita id) |

### 2.6 Estudiantes e Inscripciones

| Herramienta | Método y ruta | Parámetros | Qué devuelve | Camino |
|---|---|---|---|---|
| `get_api_v1_estudiantes` | `GET /api/v1/estudiantes` | `q` (nombre o RUDE), `estado`, `page`, `size` | Página de Estudiantes del tenant | **KEYWORD** |
| `get_api_v1_estudiantes_id` | `GET /api/v1/estudiantes/{id}` | `id` (UUID) | Un Estudiante por id | LLM (necesita id) |
| `get_api_v1_estudiantes_id_inscripciones` | `GET /api/v1/estudiantes/{id}/inscripciones` | `id` (UUID) | Historial de inscripciones (curso/paralelo/gestión) de ese Estudiante | LLM (necesita id) |

### 2.7 El catálogo `KEYWORD` en detalle

`agente/catalogo_keywords.py` mapea frases fijas a exactamente esas 8 herramientas "de listado sin id", con argumentos ya fijados según la frase — por ejemplo "profesores activos" fija `{"activo": true}` sobre `get_api_v1_profesores`, "usuarios admin" fija `{"rol": "ADMIN"}` sobre `get_api_v1_usuarios`, "mis materias" apunta a `get_api_v1_materias_mias`. El catálogo también detecta cuándo una frase que menciona "cursos" en realidad pide un filtro compuesto (ej. "estudiantes del curso X") y en ese caso **no** resuelve por `KEYWORD` — deja que escale al resolutor compuesto o al camino `LLM`, para no devolver un listado genérico donde se pidió algo filtrado.

### 2.8 Herramienta compuesta resuelta en código (sin LLM)

`agente/resolutores_compuestos.py` reconoce con una expresión regular preguntas del tipo *"estudiantes del curso 1ro de Secundaria A"* y resuelve la cadena **en Python puro**, sin dejarle esa decisión al modelo: `get_api_v1_cursos` (busca el curso por nombre) → `get_api_v1_cursos_id_paralelos` (ubica el paralelo "A") → `get_api_v1_estudiantes` (trae hasta 100 candidatos) → `get_api_v1_estudiantes_id_inscripciones` (una vez por estudiante, filtrando por `cursoId`+`paraleloId`). El comentario en el código explica el motivo: cuando no existe un endpoint ya filtrado, dejar esa cadena de 4 pasos en manos del LLM es la situación donde más tiende a alucinar, así que se resuelve de forma determinista y se reporta como si fuera camino `KEYWORD` (0 turnos).

### 2.9 Cómo el modelo aprende a encadenar las herramientas con `{id}`

Como 15 de las 23 herramientas exigen un UUID que no se puede adivinar, el `system_prompt` de `loop_agente.py` (camino `LLM`) documenta explícitamente, paso a paso, las tres cadenas más comunes: gestión → periodos (`gestiones_escolares` con `q` → leer `id` → `gestiones_escolares_id_periodos`), profesor → asignaciones (`profesores` con `q` → leer `id` → `profesores_id_asignaciones`) y curso/paralelo → estudiantes (`cursos` con `q` → `cursos_id_paralelos` → `estudiantes` → `estudiantes_id_inscripciones` por candidato). También advierte explícitamente que un parámetro de path llamado `id` es siempre un UUID de una respuesta previa — nunca un año, un nombre o un código corto — porque ese es el error más común que comete el modelo al alucinar argumentos.

---

## 3. Cómo se genera este catálogo (mecanismo + reglas de seguridad)

`DescubridorTools` descarga `GET /v3/api-docs` y, por cada operación del spec, la acepta como herramienta solo si: la ruta empieza con `/api/v1/`; no empieza con `/api/v1/auth/` (login/reset de contraseña), `/api/v1/plataforma/` (administración de tenants, reservada a `SYSADMIN`) ni `/api/v1/ai/` (el propio backend expone un módulo `shared.ai` con wrappers pensados para que *otro* LLM los consuma directo — este agente los ignora a propósito y descubre el backend "normal"); y es segura de leer — **cualquier `GET`**, o un `POST` cuyo path contenga una palabra de consulta explícita (`consultar`, `buscar`, `obtener`, `listar`). En el backend actual ningún `POST` cumple esa última condición, así que en la práctica el filtro deja pasar únicamente los 23 `GET` listados en §2 — todo lo demás (crear, actualizar, cambiar estado, borrar) queda categóricamente fuera, sin importar qué palabras tenga la ruta.

`EjecutorTools` añade una segunda capa de defensa en tiempo de ejecución: descarta cualquier argumento que el modelo haya inventado y no exista en el schema real de la herramienta (por ejemplo, si el modelo intenta mandar `anio=2026` a una herramienta que solo acepta `q`, ese argumento se descarta y se registra en el log, no se envía a EduSync).

## 4. Lo que el agente explícitamente NO puede hacer

Vale la pena decirlo con la misma precisión que el catálogo: aunque el backend de `edusync_m4` ya tiene implementadas creaciones (curso, materia, estudiante, evaluación, gestión escolar, periodo, sección), asignaciones, cambios de estado y — lo más relevante — el registro real de calificaciones (`PUT /api/v1/evaluaciones/{id}/calificaciones`), **ninguna de esas operaciones de escritura es una herramienta del agente**. El diseño es deliberadamente de solo lectura: el agente puede *consultar* el estado del sistema en lenguaje natural, pero no puede modificarlo. Esto no es una omisión pendiente — es una regla de filtrado explícita en `descubridor_tools.py` (§3) que se cumple hoy para el 100 % de los endpoints de escritura existentes.

## 5. Resto de la arquitectura (resumen)

Cada pregunta pasa por una cascada de 3 caminos — `KEYWORD` (§2.7), `LLM`/ReAct (§2.9, hasta `AGENTE_MAX_TURNOS`, default 8) y `NINGUNO` (si `IA_HABILITADA=false` o EduSync no responde) — y la respuesta siempre declara qué camino se usó, qué herramienta(s) y de qué endpoint salió el dato (`fuente`), lo que hace las respuestas auditables. En los tres caminos, **el modelo nunca redacta el texto final**: eso es siempre trabajo de `formateador_respuestas.py` (plantillas por herramienta en español); si el modelo usó herramientas pero no escribió texto, el código cae de todos modos a esa plantilla con el último resultado, así que nunca se envía una respuesta vacía o inventada. `ClienteEduSync` maneja la autenticación JWT contra `POST /api/v1/auth/login` con reintento automático si el token expira, sin loguear nunca el token ni la contraseña. Hay una capa MCP opcional (`MCP_HABILITADO=true`) que expone este mismo catálogo de 23 herramientas vía un servidor stdio (`agente/servidor_mcp.py`) en vez de HTTP directo, útil para inspeccionarlas con `@modelcontextprotocol/inspector`. El agente corre como CLI (`python main.py "pregunta"`) o como servidor FastAPI (`POST /consultar`, `GET /herramientas` para depurar qué descubrió), y `tests/` cubre cada módulo con mocks, sin depender de EduSync ni Ollama corriendo.

---

*Alcance de esta revisión: código completo de `edusync-agente-llm` (`README.md`, `main.py`, `config.py`, los 10 módulos de `agente/`) más los 8 `@RestController` del backend de `edusync_m4` que hoy exponen algo bajo `/api/v1/**` (`academico`: `CursoController`, `EstudianteController`, `EvaluacionController`, `GestionEscolarController`, `MateriaController`, `PeriodoEvaluacionController`, `ProfesorController`, `SeccionEvaluacionController`; `identidad`: `UsuarioController`, `AuthController`, `PasswordResetController`; `plataforma`: `TenantController`; `shared.ai`: `AiChatController`), leídos directamente para reconstruir con precisión qué 23 herramientas resultan del filtro de seguridad. No se ejecutó `pytest` ni se levantó el agente en vivo contra un Ollama real.*
