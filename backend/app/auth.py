import asyncio
import hashlib
import time
from typing import Any
import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.algorithms import RSAAlgorithm
from .config import Settings, get_settings
from .crowdsec import CrowdSecLapiClient
from .security import (
    emit_security_event,
    extract_tenant_claim,
    normalize_user_id_for_log,
    sanitize_route,
    verify_play_integrity_token,
)
from .tls import RuntimeTLSManager

bearer_scheme = HTTPBearer(auto_error=False)


def extract_order_manager_roles(userinfo: dict[str, Any], settings: Settings) -> set[str]:
    """
    Resolve application roles exclusively from the Keycloak UserInfo response
    (not from ID tokens) so group-to-role orchestration stays dynamic and transient.
    """
    roles: set[str] = set()

    resource_access = userinfo.get("resource_access")
    if isinstance(resource_access, dict):
        for resource_id in (settings.ORDER_MANAGER_RESOURCE_ID, settings.KEYCLOAK_CLIENT_ID):
            entry = resource_access.get(resource_id)
            if isinstance(entry, dict) and isinstance(entry.get("roles"), list):
                roles.update(str(r) for r in entry["roles"])

    for claim_key in ("roles", "permissions"):
        claim_val = userinfo.get(claim_key)
        if isinstance(claim_val, list):
            roles.update(str(r) for r in claim_val)

    realm_access = userinfo.get("realm_access")
    if isinstance(realm_access, dict) and isinstance(realm_access.get("roles"), list):
        roles.update(str(r) for r in realm_access["roles"])

    return roles


def extract_oidc_sub(userinfo: dict[str, Any]) -> str:
    """
    Strictly extract the opaque OIDC subject identifier ('sub').
    Never falls back to name, given_name, family_name, preferred_username, or email.
    """
    raw = userinfo.get("sub")
    if not isinstance(raw, str):
        return "n/a"
    cleaned = raw.strip()
    if not cleaned:
        return "n/a"
    return cleaned[:128]


def _req_security_meta(request: Request | None) -> tuple[str, str | None, str]:
    if request is None:
        return "unknown", None, "UNKNOWN /"
    source_ip = getattr(request.state, "source_ip", None) or (
        request.client.host if request.client and request.client.host else "unknown"
    )
    origin = getattr(request.state, "origin", None) or request.headers.get("origin")
    route = getattr(request.state, "route", None) or sanitize_route(request.method, request.url.path)
    return source_ip, origin, route


def _emit_auth_event(
    settings: Settings,
    request: Request | None,
    *,
    event: str,
    status_code: int,
    user_id: str | None = None,
    level: str = "WARNING",
    detail: str | None = None,
) -> None:
    source_ip, origin, route = _req_security_meta(request)
    emit_security_event(
        service_name=settings.effective_service_name,
        source_ip=source_ip,
        user_id=user_id,
        origin=origin,
        event=event,
        route=route,
        status_code=status_code,
        level=level,
        security_log_file=settings.SECURITY_LOG_FILE,
        detail=detail,
    )


def _enforce_crowdsec_identity_ban(
    settings: Settings,
    request: Request | None,
    *,
    user_id: str | None,
    tenant: str | None,
) -> None:
    if request is None:
        return
    crowdsec_client: CrowdSecLapiClient | None = getattr(
        request.app.state, "crowdsec_client", None
    )
    if crowdsec_client is None or not crowdsec_client.enabled:
        return
    ban = crowdsec_client.cache.check_identity(user_id=user_id, tenant=tenant)
    if ban is None:
        return
    event_name = (
        "crowdsec_tenant_banned"
        if ban.scope in {"tenant", "tenant_id", "organization", "org", "org_id"}
        else "crowdsec_identity_banned"
    )
    _emit_auth_event(
        settings,
        request,
        event=event_name,
        status_code=status.HTTP_403_FORBIDDEN,
        user_id=user_id,
        level="WARNING",
        detail=ban.reason,
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access blocked by security policy.",
        headers={"X-Auth-Block-Reason": "crowdsec_ban"},
    )


async def _enforce_optional_play_integrity(
    settings: Settings,
    request: Request | None,
    *,
    user_id: str | None,
) -> None:
    if not settings.PLAY_INTEGRITY_ENABLED or request is None:
        return
    # Enforce on high-risk actions and login/session verification when opted in
    path = request.url.path
    is_high_risk = (
        path == "/api/auth/session"
        or path.startswith("/api/admin/")
        or (request.method.upper() == "POST" and path in ("/api/simulations/start", "/api/customers"))
    )
    if not is_high_risk:
        return
    token = request.headers.get(settings.PLAY_INTEGRITY_HEADER)
    ok, reason = await verify_play_integrity_token(
        token=token,
        verify_url=settings.PLAY_INTEGRITY_VERIFY_URL,
    )
    if not ok:
        _emit_auth_event(
            settings,
            request,
            event="play_integrity_failed",
            status_code=status.HTTP_403_FORBIDDEN,
            user_id=user_id,
            level="ERROR",
            detail=reason,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="App integrity verification failed.",
            headers={"X-Auth-Block-Reason": "integrity_failed"},
        )


class KeycloakAuthService:
    def __init__(self, settings: Settings, tls_manager: RuntimeTLSManager) -> None:
        self._settings = settings
        self._tls_manager = tls_manager
        self._jwks: dict[str, Any] = {}
        self._jwks_fetched_at: float = 0.0
        self._userinfo_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lock = asyncio.Lock()
        self._jwks_ttl_seconds = 300.0
        self._userinfo_ttl_seconds = 15.0

    async def _fetch_jwks(self, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not force and self._jwks and (now - self._jwks_fetched_at) < self._jwks_ttl_seconds:
            return self._jwks

        async with self._lock:
            now = time.monotonic()
            if not force and self._jwks and (now - self._jwks_fetched_at) < self._jwks_ttl_seconds:
                return self._jwks

            async with httpx.AsyncClient(
                timeout=10.0,
                verify=self._tls_manager.get_outbound_ssl_context(),
            ) as client:
                response = await client.get(self._settings.keycloak_jwks_url)
                response.raise_for_status()
                payload = response.json()

            keys_by_kid: dict[str, Any] = {}
            for jwk in payload.get("keys", []):
                kid = jwk.get("kid")
                if kid and jwk.get("kty") == "RSA":
                    keys_by_kid[kid] = RSAAlgorithm.from_jwk(jwk)

            self._jwks = keys_by_kid
            self._jwks_fetched_at = time.monotonic()
            return self._jwks

    async def _query_userinfo(
        self, token: str, request: Request | None = None, jwt_sub: str | None = None
    ) -> dict[str, Any]:
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = time.monotonic()
        cached = self._userinfo_cache.get(token_hash)
        if cached and (now - cached[0]) < self._userinfo_ttl_seconds:
            return cached[1]

        async with httpx.AsyncClient(
            timeout=10.0,
            verify=self._tls_manager.get_outbound_ssl_context(),
        ) as client:
            response = await client.get(
                self._settings.keycloak_userinfo_url,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )

        if response.status_code in (401, 403):
            self._userinfo_cache.pop(token_hash, None)
            _emit_auth_event(
                self._settings,
                request,
                event="auth_userinfo_rejected",
                status_code=status.HTTP_401_UNAUTHORIZED,
                user_id=jwt_sub,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session token is inactive or revoked at Keycloak UserInfo",
            )
        response.raise_for_status()
        userinfo = response.json()

        # Keep transient cache bounded and strictly in-memory
        if len(self._userinfo_cache) > 500:
            self._userinfo_cache.clear()
        self._userinfo_cache[token_hash] = (now, userinfo)
        return userinfo

    async def validate_and_authorize(
        self,
        token: str,
        required_roles: tuple[str, ...] | None = None,
        request: Request | None = None,
    ) -> dict[str, Any]:
        try:
            unverified_header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as exc:
            _emit_auth_event(
                self._settings,
                request,
                event="invalid_jwt",
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="malformed_jwt_header",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Malformed JWT header: {exc}",
            ) from exc

        kid = unverified_header.get("kid")
        if not kid:
            _emit_auth_event(
                self._settings,
                request,
                event="invalid_jwt",
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="missing_kid",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token header missing key id (kid)",
            )

        keys = await self._fetch_jwks()
        public_key = keys.get(kid)
        if public_key is None:
            keys = await self._fetch_jwks(force=True)
            public_key = keys.get(kid)

        if public_key is None:
            _emit_auth_event(
                self._settings,
                request,
                event="invalid_jwt",
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="unknown_signing_kid",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Signing key not found in Keycloak JWKS",
            )

        decode_options = {
            "verify_aud": bool(self._settings.KEYCLOAK_AUDIENCE),
            "verify_exp": True,
            "verify_iss": True,
            "require": ["exp", "sub"],
        }
        decode_kwargs: dict[str, Any] = {
            "algorithms": ["RS256"],
            "issuer": self._settings.keycloak_issuer,
            "options": decode_options,
        }
        if self._settings.KEYCLOAK_AUDIENCE:
            decode_kwargs["audience"] = self._settings.KEYCLOAK_AUDIENCE

        try:
            claims = jwt.decode(token, public_key, **decode_kwargs)
        except jwt.PyJWTError as exc:
            _emit_auth_event(
                self._settings,
                request,
                event="invalid_jwt",
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=type(exc).__name__,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid or expired token: {exc}",
            ) from exc

        if not self._settings.KEYCLOAK_AUDIENCE:
            azp = claims.get("azp")
            aud = claims.get("aud", [])
            aud_list = [aud] if isinstance(aud, str) else list(aud)
            if azp != self._settings.KEYCLOAK_CLIENT_ID and self._settings.KEYCLOAK_CLIENT_ID not in aud_list:
                _emit_auth_event(
                    self._settings,
                    request,
                    event="invalid_jwt",
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    user_id=normalize_user_id_for_log(claims.get("sub")),
                    detail="audience_mismatch",
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token was not issued for configured Keycloak client",
                )

        jwt_sub = normalize_user_id_for_log(claims.get("sub"))
        jwt_tenant = extract_tenant_claim(claims)
        if request is not None:
            request.state.user_id = jwt_sub
            request.state.tenant = jwt_tenant

        # Check local CrowdSec ban cache immediately after JWT verification (zero latency, shields Keycloak)
        _enforce_crowdsec_identity_ban(
            self._settings,
            request,
            user_id=jwt_sub,
            tenant=jwt_tenant,
        )

        userinfo = await self._query_userinfo(token, request=request, jwt_sub=jwt_sub)
        resolved_sub = extract_oidc_sub(userinfo)
        log_sub = normalize_user_id_for_log(resolved_sub) or jwt_sub
        resolved_tenant = extract_tenant_claim(claims, userinfo)
        if request is not None:
            request.state.user_id = log_sub
            request.state.tenant = resolved_tenant

        # Re-check if UserInfo returned a different canonical sub or tenant claim
        if log_sub != jwt_sub or resolved_tenant != jwt_tenant:
            _enforce_crowdsec_identity_ban(
                self._settings,
                request,
                user_id=log_sub,
                tenant=resolved_tenant,
            )

        await _enforce_optional_play_integrity(self._settings, request, user_id=log_sub)

        roles = extract_order_manager_roles(userinfo, self._settings)
        allowed_roles = required_roles or (self._settings.ORDER_MANAGER_ROLE,)
        if not any(_has_role(roles, role, self._settings) for role in allowed_roles):
            _emit_auth_event(
                self._settings,
                request,
                event="permission_denied",
                status_code=status.HTTP_403_FORBIDDEN,
                user_id=log_sub,
                detail="missing_required_role",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required {' or '.join(repr(r) for r in allowed_roles)} permission profile",
            )

        return {
            "sub": resolved_sub,
            "tenant": resolved_tenant,
            "userinfo": userinfo,
            "roles": sorted(roles),
            "is_operator": _has_role(roles, self._settings.ORDER_MANAGER_ROLE, self._settings),
            "is_admin": _has_role(roles, self._settings.ADMIN_ROLE, self._settings),
        }


def _has_role(roles: set[str], required_role: str, settings: Settings) -> bool:
    prefixed_role = f"{settings.ORDER_MANAGER_RESOURCE_ID}:{required_role}"
    return required_role in roles or prefixed_role in roles


_auth_service: KeycloakAuthService | None = None


def get_auth_service(settings: Settings = Depends(get_settings)) -> KeycloakAuthService:
    global _auth_service
    if _auth_service is None:
        _auth_service = KeycloakAuthService(settings, RuntimeTLSManager.get_instance(settings))
    return _auth_service


def _require_bearer_credentials(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    settings: Settings,
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        _emit_auth_event(
            settings,
            request,
            event="auth_missing_token",
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing_bearer_token",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
        )
    return credentials.credentials


async def require_authenticated_app_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    auth_service: KeycloakAuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    token = _require_bearer_credentials(request, credentials, settings)
    return await auth_service.validate_and_authorize(
        token,
        required_roles=(settings.ORDER_MANAGER_ROLE, settings.ADMIN_ROLE),
        request=request,
    )


async def require_order_manager_operator(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    auth_service: KeycloakAuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    token = _require_bearer_credentials(request, credentials, settings)
    return await auth_service.validate_and_authorize(
        token,
        required_roles=(settings.ORDER_MANAGER_ROLE,),
        request=request,
    )


async def require_pac_admin(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    auth_service: KeycloakAuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    token = _require_bearer_credentials(request, credentials, settings)
    return await auth_service.validate_and_authorize(
        token,
        required_roles=(settings.ADMIN_ROLE,),
        request=request,
    )
