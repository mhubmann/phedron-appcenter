import asyncio
import hashlib
import logging
import os
import signal
import ssl
from pathlib import Path
from .config import Settings

logger = logging.getLogger("phedron.tls")


def _file_digest(path_str: str) -> str | None:
    if not path_str:
        return None
    path = Path(path_str)
    if not path.is_file():
        return None
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


class RuntimeTLSManager:
    """
    Manages server and outbound TLS 1.3+ contexts with zero-restart runtime
    certificate rotation via OpenSSL SNI context swapping and file polling / SIGHUP.
    """

    _instance: "RuntimeTLSManager | None" = None

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._base_server_ctx: ssl.SSLContext | None = None
        self._active_server_ctx: ssl.SSLContext | None = None
        self._server_digest: tuple[str | None, str | None, str | None] = (None, None, None)

        self._outbound_ctx: ssl.SSLContext | None = None
        self._outbound_digest: str | None = None
        self._outbound_generation: int = 0

        self._watcher_task: asyncio.Task[None] | None = None
        self._reload_lock = asyncio.Lock()

        if self._settings.TLS_ENABLED:
            self._init_server_context()
        self._init_outbound_context()

    @classmethod
    def get_instance(cls, settings: Settings) -> "RuntimeTLSManager":
        if cls._instance is None:
            cls._instance = cls(settings)
        return cls._instance

    @property
    def tls_enabled(self) -> bool:
        return self._settings.TLS_ENABLED

    @property
    def tls_min_version_label(self) -> str:
        return "TLSv1.2+" if self._settings.TLS_ALLOW_TLS12 else "TLSv1.3+"

    @property
    def server_ssl_context(self) -> ssl.SSLContext | None:
        return self._base_server_ctx

    @property
    def outbound_generation(self) -> int:
        return self._outbound_generation

    def get_outbound_ssl_context(self) -> ssl.SSLContext:
        if self._outbound_ctx is None:
            self._init_outbound_context()
        assert self._outbound_ctx is not None
        return self._outbound_ctx

    def _apply_tls_version_policy(self, ctx: ssl.SSLContext) -> None:
        if self._settings.TLS_ALLOW_TLS12:
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        else:
            if not ssl.HAS_TLSv1_3:
                raise RuntimeError("OpenSSL in this container does not support TLS 1.3.")
            ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.maximum_version = ssl.TLSVersion.MAXIMUM_SUPPORTED
        ctx.options |= ssl.OP_NO_COMPRESSION

    def _build_server_ssl_context(self) -> ssl.SSLContext:
        cert_file = self._settings.TLS_CERT_FILE
        key_file = self._settings.TLS_KEY_FILE
        if not Path(cert_file).is_file() or not Path(key_file).is_file():
            raise FileNotFoundError(
                f"Backend TLS is enabled but certificate or key file is missing "
                f"(TLS_CERT_FILE={cert_file!r}, TLS_KEY_FILE={key_file!r})."
            )

        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._apply_tls_version_policy(ctx)
        ctx.load_cert_chain(certfile=cert_file, keyfile=key_file)

        if self._settings.TLS_CA_FILE and Path(self._settings.TLS_CA_FILE).is_file():
            ctx.load_verify_locations(cafile=self._settings.TLS_CA_FILE)
        if self._settings.TLS_REQUIRE_CLIENT_CERT:
            if not self._settings.TLS_CA_FILE or not Path(self._settings.TLS_CA_FILE).is_file():
                raise FileNotFoundError(
                    f"TLS_REQUIRE_CLIENT_CERT=true requires an existing TLS_CA_FILE={self._settings.TLS_CA_FILE!r}."
                )
            ctx.verify_mode = ssl.CERT_REQUIRED

        return ctx

    def _sni_callback(
        self,
        ssl_sock: ssl.SSLObject,
        _server_name: str | None,
        _initial_ctx: ssl.SSLContext,
    ) -> None:
        active = self._active_server_ctx
        if active is not None:
            ssl_sock.context = active

    def _init_server_context(self) -> None:
        initial_ctx = self._build_server_ssl_context()
        base_ctx = self._build_server_ssl_context()
        base_ctx.sni_callback = self._sni_callback

        self._active_server_ctx = initial_ctx
        self._base_server_ctx = base_ctx
        self._server_digest = (
            _file_digest(self._settings.TLS_CERT_FILE),
            _file_digest(self._settings.TLS_KEY_FILE),
            _file_digest(self._settings.TLS_CA_FILE),
        )
        logger.info(
            "Loaded server TLS certificate (%s, min=%s).",
            self._settings.TLS_CERT_FILE,
            self.tls_min_version_label,
        )

    def _build_outbound_ssl_context(self) -> ssl.SSLContext:
        if self._settings.TLS_SKIP_ISSUER_VALIDATION and not self._settings.is_test_or_staging:
            raise ValueError(
                "TLS_SKIP_ISSUER_VALIDATION=true is strictly forbidden outside test/staging environments."
            )

        ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
        self._apply_tls_version_policy(ctx)

        ca_bundle = self._settings.TLS_EXTRA_CA_BUNDLE
        if ca_bundle:
            if not Path(ca_bundle).is_file():
                raise FileNotFoundError(f"Configured TLS_EXTRA_CA_BUNDLE does not exist: {ca_bundle!r}")
            ctx.load_verify_locations(cafile=ca_bundle)

        if self._settings.TLS_SKIP_ISSUER_VALIDATION and self._settings.is_test_or_staging:
            logger.warning(
                "Issuer validation disabled for outbound TLS in %s environment.",
                self._settings.APP_ENV,
            )
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE

        return ctx

    def _init_outbound_context(self) -> None:
        self._outbound_ctx = self._build_outbound_ssl_context()
        self._outbound_digest = _file_digest(self._settings.TLS_EXTRA_CA_BUNDLE)
        self._outbound_generation += 1

    async def reload_if_changed(self, force: bool = False) -> None:
        async with self._reload_lock:
            if self._settings.TLS_ENABLED:
                current_server_digest = (
                    _file_digest(self._settings.TLS_CERT_FILE),
                    _file_digest(self._settings.TLS_KEY_FILE),
                    _file_digest(self._settings.TLS_CA_FILE),
                )
                if force or current_server_digest != self._server_digest:
                    try:
                        new_ctx = self._build_server_ssl_context()
                        self._active_server_ctx = new_ctx
                        if self._base_server_ctx is not None:
                            self._base_server_ctx.load_cert_chain(
                                certfile=self._settings.TLS_CERT_FILE,
                                keyfile=self._settings.TLS_KEY_FILE,
                            )
                            if self._settings.TLS_CA_FILE and Path(self._settings.TLS_CA_FILE).is_file():
                                self._base_server_ctx.load_verify_locations(cafile=self._settings.TLS_CA_FILE)
                        self._server_digest = current_server_digest
                        logger.info("Hot-reloaded server TLS certificate at runtime.")
                    except Exception as exc:
                        logger.error("Failed runtime server certificate reload; keeping active cert: %s", exc)

            current_outbound_digest = _file_digest(self._settings.TLS_EXTRA_CA_BUNDLE)
            if force or current_outbound_digest != self._outbound_digest:
                try:
                    self._outbound_ctx = self._build_outbound_ssl_context()
                    self._outbound_digest = current_outbound_digest
                    self._outbound_generation += 1
                    logger.info("Hot-reloaded outbound TLS CA bundle (gen=%d).", self._outbound_generation)
                except Exception as exc:
                    logger.error("Failed runtime outbound CA reload; keeping active context: %s", exc)

    def start_watcher(self) -> None:
        if self._watcher_task is not None:
            return
        self._register_sighup()
        self._watcher_task = asyncio.create_task(self._watch_loop())

    async def stop_watcher(self) -> None:
        if self._watcher_task is not None:
            self._watcher_task.cancel()
            try:
                await self._watcher_task
            except asyncio.CancelledError:
                pass
            self._watcher_task = None

    def _register_sighup(self) -> None:
        if os.name != "posix" or not hasattr(signal, "SIGHUP"):
            return
        try:
            loop = asyncio.get_running_loop()
            loop.add_signal_handler(
                signal.SIGHUP,
                lambda: asyncio.create_task(self.reload_if_changed(force=True)),
            )
        except (NotImplementedError, RuntimeError):
            pass

    async def _watch_loop(self) -> None:
        interval = max(1.0, self._settings.TLS_RELOAD_INTERVAL_SECONDS)
        while True:
            await asyncio.sleep(interval)
            await self.reload_if_changed(force=False)
