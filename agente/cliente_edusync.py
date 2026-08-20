"""Cliente HTTP hacia el backend de EduSync (Spring Boot).

Se encarga de autenticar contra `/api/v1/auth/login`, mantener el token JWT en
memoria y ejecutar llamadas genericas a cualquier endpoint REST, reintentando
una vez si el token expiro (401).

Regla de seguridad: nunca se loguea el token JWT, la contrasena, ni el cuerpo
completo de las respuestas (pueden contener datos de usuarios).
"""
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class EduSyncNoDisponibleError(RuntimeError):
    """EduSync no responde (backend caido o URL incorrecta)."""

    def __init__(self, base_url: str):
        super().__init__(f"EduSync no disponible en {base_url} — ¿está el backend corriendo?")


class ClienteEduSync:
    """Cliente async hacia la API REST de EduSync, con autenticacion JWT."""

    def __init__(self, base_url: str, email: str, password: str, timeout: float = 30.0):
        self._base_url = base_url.rstrip("/")
        self._email = email
        self._password = password
        self._token: str | None = None
        self._client = httpx.AsyncClient(base_url=self._base_url, timeout=timeout)

    async def cerrar(self) -> None:
        """Cierra la conexion HTTP subyacente. Llamar al finalizar el proceso."""
        await self._client.aclose()

    async def autenticar(self) -> str:
        """Obtiene un JWT nuevo llamando a POST /api/v1/auth/login y lo guarda en memoria."""
        try:
            respuesta = await self._client.post(
                "/api/v1/auth/login",
                json={"email": self._email, "password": self._password},
            )
        except httpx.ConnectError as exc:
            raise EduSyncNoDisponibleError(self._base_url) from exc

        if respuesta.status_code >= 500:
            raise RuntimeError(f"EduSync respondio con error de servidor ({respuesta.status_code}) al autenticar")
        if respuesta.status_code >= 400:
            raise RuntimeError(f"EduSync rechazo la autenticacion (status {respuesta.status_code})")

        datos = respuesta.json()
        token = (
            datos.get("token")
            or datos.get("accessToken")
            or datos.get("access_token")
            or datos.get("jwt")
        )
        if not token:
            raise RuntimeError("La respuesta de login de EduSync no incluyo un token reconocible")

        self._token = token
        logger.info("Autenticacion contra EduSync exitosa")
        return token

    async def obtener_token(self) -> str:
        """Devuelve el token JWT actual, autenticando primero si aun no existe."""
        if not self._token:
            await self.autenticar()
        assert self._token is not None
        return self._token

    async def obtener_spec_openapi(self) -> dict[str, Any]:
        """Descarga el spec OpenAPI de EduSync (GET /v3/api-docs). No requiere autenticacion."""
        try:
            respuesta = await self._client.get("/v3/api-docs")
        except httpx.ConnectError as exc:
            raise EduSyncNoDisponibleError(self._base_url) from exc

        if respuesta.status_code >= 400:
            raise RuntimeError(f"No se pudo obtener el spec OpenAPI de EduSync (status {respuesta.status_code})")
        return respuesta.json()

    async def llamar_endpoint(
        self,
        metodo: str,
        path: str,
        body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        _reintentado: bool = False,
    ) -> dict[str, Any]:
        """Ejecuta cualquier endpoint REST de EduSync con el Bearer token actual.

        Si la respuesta es 401 (token expirado/invalido), reautentica una sola
        vez y reintenta la misma llamada. Los errores 5xx se propagan como
        excepciones descriptivas.
        """
        token = await self.obtener_token()
        headers = {"Authorization": f"Bearer {token}"}

        logger.info("Llamando a EduSync: %s %s", metodo.upper(), path)
        try:
            respuesta = await self._client.request(
                metodo.upper(), path, json=body, params=params, headers=headers
            )
        except httpx.ConnectError as exc:
            raise EduSyncNoDisponibleError(self._base_url) from exc

        if respuesta.status_code == 401 and not _reintentado:
            logger.info("Token de EduSync expirado o invalido, reautenticando")
            self._token = None
            await self.autenticar()
            return await self.llamar_endpoint(metodo, path, body=body, params=params, _reintentado=True)

        if respuesta.status_code >= 500:
            raise RuntimeError(f"EduSync respondio con error de servidor ({respuesta.status_code}) en {metodo.upper()} {path}")
        if respuesta.status_code >= 400:
            raise RuntimeError(f"EduSync respondio {respuesta.status_code} en {metodo.upper()} {path}")

        if respuesta.status_code == 204 or not respuesta.content:
            return {}
        return respuesta.json()
