import asyncio
import logging
import uvicorn
from .config import get_settings
from .telemetry import configure_structured_logging
from .tls import RuntimeTLSManager

_settings = get_settings()
if _settings.OTEL_LOG_CORRELATION:
    configure_structured_logging(_settings.OTEL_SERVICE_NAME)
else:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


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
    tls_manager = RuntimeTLSManager.get_instance(settings)

    config = RuntimeTLSUvicornConfig(
        "app.main:app",
        host=settings.BACKEND_HOST,
        port=settings.BACKEND_PORT,
        log_level="info",
        tls_manager=tls_manager,
    )
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    asyncio.run(main())
