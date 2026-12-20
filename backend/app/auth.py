import asyncio
import hashlib
import time
from typing import Any
import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.algorithms import RSAAlgorithm
from .config import Settings, get_settings
from .tls import RuntimeTLSManager

bearer_scheme = HTTPBearer(auto_error=True)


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

    async def _query_userinfo(self, token: str) -> dict[str, Any]:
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
        self, token: str, required_roles: tuple[str, ...] | None = None
    ) -> dict[str, Any]:
        try:
            unverified_header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Malformed JWT header: {exc}",
            ) from exc

        kid = unverified_header.get("kid")
        if not kid:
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
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Signing key not found in Keycloak JWKS",
            )

        decode_options = {"verify_aud": bool(self._settings.KEYCLOAK_AUDIENCE)}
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
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid or expired token: {exc}",
            ) from exc

        if not self._settings.KEYCLOAK_AUDIENCE:
            azp = claims.get("azp")
            aud = claims.get("aud", [])
            aud_list = [aud] if isinstance(aud, str) else list(aud)
            if azp != self._settings.KEYCLOAK_CLIENT_ID and self._settings.KEYCLOAK_CLIENT_ID not in aud_list:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token was not issued for configured Keycloak client",
                )

        userinfo = await self._query_userinfo(token)
        roles = extract_order_manager_roles(userinfo, self._settings)
        allowed_roles = required_roles or (self._settings.ORDER_MANAGER_ROLE,)
        if not any(_has_role(roles, role, self._settings) for role in allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required {' or '.join(repr(r) for r in allowed_roles)} permission profile",
            )

        return {
            "sub": extract_oidc_sub(userinfo),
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


async def require_authenticated_app_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    auth_service: KeycloakAuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return await auth_service.validate_and_authorize(
        credentials.credentials,
        required_roles=(settings.ORDER_MANAGER_ROLE, settings.ADMIN_ROLE),
    )


async def require_order_manager_operator(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    auth_service: KeycloakAuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return await auth_service.validate_and_authorize(
        credentials.credentials,
        required_roles=(settings.ORDER_MANAGER_ROLE,),
    )


async def require_pac_admin(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    auth_service: KeycloakAuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return await auth_service.validate_and_authorize(
        credentials.credentials,
        required_roles=(settings.ADMIN_ROLE,),
    )
