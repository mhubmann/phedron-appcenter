import asyncio
import time
import httpx
from .config import Settings
from .tls import RuntimeTLSManager


class OMSTokenManager:
    """Async-safe singleton OAuth2 token manager with 45s proactive refresh and hot-reloadable TLS."""

    REFRESH_BUFFER_SECONDS = 45.0

    _instance: "OMSTokenManager | None" = None

    def __init__(self, settings: Settings, tls_manager: RuntimeTLSManager) -> None:
        self._settings = settings
        self._tls_manager = tls_manager
        self._lock = asyncio.Lock()
        self._access_token: str | None = None
        self._expires_at: float = 0.0
        self._client_generation = tls_manager.outbound_generation
        self._http_client = httpx.AsyncClient(
            timeout=settings.OMS_REQUEST_TIMEOUT_SECONDS,
            verify=tls_manager.get_outbound_ssl_context(),
        )

    @classmethod
    def get_instance(cls, settings: Settings) -> "OMSTokenManager":
        if cls._instance is None:
            cls._instance = cls(settings, RuntimeTLSManager.get_instance(settings))
        return cls._instance

    async def _get_http_client(self) -> httpx.AsyncClient:
        current_gen = self._tls_manager.outbound_generation
        if current_gen != self._client_generation:
            old_client = self._http_client
            self._http_client = httpx.AsyncClient(
                timeout=self._settings.OMS_REQUEST_TIMEOUT_SECONDS,
                verify=self._tls_manager.get_outbound_ssl_context(),
            )
            self._client_generation = current_gen
            await old_client.aclose()
        return self._http_client

    def _is_token_valid(self) -> bool:
        if not self._access_token:
            return False
        return time.monotonic() < (self._expires_at - self.REFRESH_BUFFER_SECONDS)

    async def get_access_token(
        self,
        *,
        force_refresh: bool = False,
        invalidate_if_matches: str | None = None,
    ) -> str:
        if (
            not force_refresh
            and (invalidate_if_matches is None or self._access_token != invalidate_if_matches)
            and self._is_token_valid()
            and self._access_token
        ):
            return self._access_token

        async with self._lock:
            if invalidate_if_matches is not None and self._access_token == invalidate_if_matches:
                self._access_token = None
                self._expires_at = 0.0

            if not force_refresh and self._is_token_valid() and self._access_token:
                return self._access_token

            data = {
                "grant_type": "client_credentials",
                "client_id": self._settings.OMS_CLIENT_ID,
                "client_secret": self._settings.OMS_CLIENT_SECRET,
            }
            if self._settings.OMS_OAUTH_SCOPE:
                data["scope"] = self._settings.OMS_OAUTH_SCOPE

            http_client = await self._get_http_client()
            response = await http_client.post(
                self._settings.OMS_OAUTH_TOKEN_URL,
                data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            response.raise_for_status()
            token_payload = response.json()

            access_token = token_payload["access_token"]
            expires_in = float(token_payload.get("expires_in", 300))

            self._access_token = access_token
            self._expires_at = time.monotonic() + expires_in
            return access_token

    async def invalidate_token(self) -> None:
        async with self._lock:
            self._access_token = None
            self._expires_at = 0.0

    async def close(self) -> None:
        await self._http_client.aclose()
