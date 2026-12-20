import asyncio
import logging
import uvicorn
from .config import get_settings
from .logging_config import (
    build_uvicorn_log_config,
    configure_ndjson_logging,
    normalize_log_level,
)
from .tls import RuntimeTLSManager

_settings = get_settings()
_service_name = _settings.effective_service_name
_log_level = normalize_log_level(_settings.LOG_LEVEL)
configure_ndjson_logging(_service_name, _log_level)

logger = logging.getLogger("phedron.backend.server")


class RuntimeTLSUvicornConfig(uvicorn.Config):
    """Uvicorn Config injecting the hot-reloadable TLS 1.3+ SSLContext."""

    def __init__(self, *args, tls_manager: RuntimeTLSManager, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._tls_manager = tls_manager

    def load(self) -> None:
        super().load()
        if self._tls_manager.tls_enabled:
            self.ssl = self._tls_manager.server_ssl_context


async def main() -> None:
    settings = get_settings()
    service_name = settings.effective_service_name
    log_level = normalize_log_level(settings.LOG_LEVEL)
    tls_manager = RuntimeTLSManager.get_instance(settings)

    logger.info(
        "Starting backend server (host=%s, port=%d, tls_enabled=%s, log_level=%s)",
        settings.BACKEND_HOST,
        settings.BACKEND_PORT,
        settings.TLS_ENABLED,
        log_level,
    )

    config = RuntimeTLSUvicornConfig(
        "app.main:app",
        host=settings.BACKEND_HOST,
        port=settings.BACKEND_PORT,
        log_level=log_level.lower(),
        log_config=build_uvicorn_log_config(service_name, log_level),
        tls_manager=tls_manager,
    )
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    asyncio.run(main())
