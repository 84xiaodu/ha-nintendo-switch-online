"""Pure-async Nintendo Switch Online (Coral v4 / NSO 3.6.0) API client."""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
from datetime import UTC, datetime
import hashlib
import hmac
import json
import logging
import secrets
import socket
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp

from .const import (
    CORAL_STATUS_INVALID_TOKEN,
    CORAL_STATUS_NSA_NOT_LINKED,
    CORAL_STATUS_OK,
    CORAL_STATUS_TOKEN_EXPIRED,
    CORAL_STATUS_UPGRADE_REQUIRED,
    NA_AUTHORIZE_URL,
    NA_SESSION_TOKEN_URL,
    NA_TOKEN_URL,
    NA_USER_ME_URL,
    NXAPI_AUTH_ISSUER_FALLBACK,
    NXAPI_AUTH_SCOPE,
    NXAPI_AUTH_TOKEN_ENDPOINT_FALLBACK,
    NXAPI_CLI_CLIENT_ID,
    NXAPI_GIT_REVISION,
    NXAPI_PROTECTED_RESOURCE_URL,
    NXAPI_USER_AGENT,
    NXAPI_ZNCA_BASE_URL,
    PLATFORM_NAMES,
    PRESENCE_ONLINE_STATES,
    ZNC_BASE_URL,
    ZNCA_API_COMPATIBILITY_VERSION,
    ZNCA_CLIENT_ID,
    ZNCA_FALLBACK_VERSION,
    ZNCA_OAUTH_SCOPE,
    ZNCA_PLATFORM,
    ZNCA_PLATFORM_VERSION,
    ZNCA_REDIRECT_URI,
)

_LOGGER = logging.getLogger(__name__)

_HTTP_TIMEOUT = aiohttp.ClientTimeout(total=25, connect=10)
_RETRY_ATTEMPTS = 2


class NintendoError(Exception):
    """Base error for Nintendo Switch Online client."""


class NintendoAuthError(NintendoError):
    """Authentication or authorization failure."""


class NintendoConnectionError(NintendoError):
    """Network, timeout, or upstream service error."""


class NintendoNoNsaError(NintendoAuthError):
    """Nintendo Account is not linked to a Switch Network Service Account."""


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _b64_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.b64decode(encoded + padding)


def _ts_to_iso(ts: int | float | None) -> str | None:
    if not ts:
        return None
    try:
        return datetime.fromtimestamp(float(ts), tz=UTC).isoformat()
    except (OSError, OverflowError, ValueError):
        return None


def _minutes_to_hours(minutes: int | float | None) -> float | None:
    if minutes is None:
        return None
    try:
        return round(float(minutes) / 60.0, 1)
    except (TypeError, ValueError):
        return None


@dataclass(slots=True)
class GameInfo:
    """Structured game metadata from Coral API."""

    name: str
    image_uri: str | None = None
    shop_uri: str | None = None
    total_play_time_minutes: int = 0
    first_played_at: int = 0
    sys_description: str | None = None

    @property
    def total_play_time_hours(self) -> float:
        return round(self.total_play_time_minutes / 60.0, 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "cover": self.image_uri,
            "shop_uri": self.shop_uri,
            "play_time_minutes": self.total_play_time_minutes,
            "play_time_hours": self.total_play_time_hours,
            "first_played_at": _ts_to_iso(self.first_played_at),
            "sys_description": self.sys_description or None,
        }


@dataclass(slots=True)
class PresenceInfo:
    """Structured Switch / Switch 2 presence."""

    state: str = "OFFLINE"
    platform_id: int | None = None
    updated_at: int = 0
    logout_at: int = 0
    game: GameInfo | None = None

    @property
    def is_online(self) -> bool:
        return self.state in PRESENCE_ONLINE_STATES

    @property
    def platform_name(self) -> str | None:
        if self.platform_id is None:
            return None
        return PLATFORM_NAMES.get(self.platform_id, f"Nintendo ({self.platform_id})")


@dataclass(slots=True)
class FriendInfo:
    """Structured friend data from /v4/Friend/List."""

    user_id: int
    nsa_id: str
    name: str
    image_uri: str | None
    is_favorite: bool
    note: str | None
    presence: PresenceInfo

    @property
    def is_online(self) -> bool:
        return self.presence.is_online

    def to_summary_dict(self) -> dict[str, Any]:
        game = self.presence.game
        return {
            "name": self.name,
            "nsa_id": self.nsa_id,
            "state": self.presence.state,
            "is_online": self.is_online,
            "is_favorite": self.is_favorite,
            "platform": self.presence.platform_name,
            "avatar": self.image_uri,
            "game": game.name if game else None,
            "game_cover": game.image_uri if game else None,
            "play_time_hours": game.total_play_time_hours if game else None,
            "sys_description": game.sys_description if game else None,
            "updated_at": _ts_to_iso(self.presence.updated_at),
        }


@dataclass(slots=True)
class SelfUserInfo:
    """Structured current user profile & presence from /v4/User/ShowSelf."""

    user_id: int
    nsa_id: str
    name: str
    image_uri: str | None
    friend_code: str | None
    presence: PresenceInfo


@dataclass(slots=True)
class NintendoSnapshot:
    """Complete polled snapshot for a Nintendo Switch Online account."""

    user: SelfUserInfo
    friends: list[FriendInfo] = field(default_factory=list)
    play_log: list[GameInfo] = field(default_factory=list)
    znca_version: str = ZNCA_FALLBACK_VERSION

    @property
    def online_friends(self) -> list[FriendInfo]:
        return [f for f in self.friends if f.is_online]


def _parse_game(raw: Any) -> GameInfo | None:
    if not isinstance(raw, dict) or not raw.get("name"):
        return None
    return GameInfo(
        name=str(raw["name"]),
        image_uri=raw.get("imageUri") or None,
        shop_uri=raw.get("shopUri") or None,
        total_play_time_minutes=int(raw.get("totalPlayTime") or 0),
        first_played_at=int(raw.get("firstPlayedAt") or 0),
        sys_description=raw.get("sysDescription") or None,
    )


def _parse_presence(raw: Any) -> PresenceInfo:
    if not isinstance(raw, dict):
        return PresenceInfo()
    platform_raw = raw.get("platform")
    platform_id = int(platform_raw) if isinstance(platform_raw, int) else None
    return PresenceInfo(
        state=str(raw.get("state") or "OFFLINE").upper(),
        platform_id=platform_id,
        updated_at=int(raw.get("updatedAt") or 0),
        logout_at=int(raw.get("logoutAt") or 0),
        game=_parse_game(raw.get("game")),
    )


class NintendoAccountAuth:
    """PKCE OAuth helper for Nintendo Account login."""

    @staticmethod
    def generate_auth_url() -> tuple[str, str, str]:
        """Generate (authorize_url, state, code_verifier)."""
        state = _b64url_encode(secrets.token_bytes(36))
        verifier = _b64url_encode(secrets.token_bytes(32))
        challenge = _b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())
        params = {
            "state": state,
            "redirect_uri": ZNCA_REDIRECT_URI,
            "client_id": ZNCA_CLIENT_ID,
            "scope": ZNCA_OAUTH_SCOPE,
            "response_type": "session_token_code",
            "session_token_code_challenge": challenge,
            "session_token_code_challenge_method": "S256",
            "theme": "login_form",
        }
        return f"{NA_AUTHORIZE_URL}?{urlencode(params)}", state, verifier

    @staticmethod
    def parse_callback_url(
        callback_url: str, expected_state: str | None = None
    ) -> str:
        """Extract session_token_code from pasted npf71b963c1b7b6d119://auth#... URL."""
        raw = (callback_url or "").strip()
        if not raw:
            raise NintendoAuthError("Empty redirect URL")

        # Allow direct session_token_code JWT paste as a convenience
        if raw.startswith("eyJ") and raw.count(".") == 2 and "://" not in raw:
            return raw

        parsed = urlparse(raw)
        params = parse_qs(parsed.fragment) if parsed.fragment else parse_qs(parsed.query)
        if not params and "session_token_code=" in raw:
            # Handle pasted fragment without scheme
            frag = raw.split("#", 1)[-1]
            params = parse_qs(frag)

        if "error" in params:
            err = params.get("error_description", params["error"])[0]
            raise NintendoAuthError(f"Nintendo OAuth error: {err}")

        if expected_state and "state" in params:
            got_state = params["state"][0]
            if got_state != expected_state:
                raise NintendoAuthError(
                    "OAuth state mismatch — please use the link from the current dialog"
                )

        codes = params.get("session_token_code")
        if not codes or not codes[0]:
            raise NintendoAuthError(
                "No session_token_code found in the pasted URL"
            )
        return codes[0]


async def _request_with_retry(
    session: aiohttp.ClientSession,
    method: str,
    url: str,
    **kwargs: Any,
) -> tuple[int, dict[str, str], bytes]:
    """Perform an HTTP request with retry on transient network/SSL errors."""
    last_exc: Exception | None = None
    for attempt in range(_RETRY_ATTEMPTS):
        try:
            async with session.request(method, url, **kwargs) as resp:
                body = await resp.read()
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return resp.status, headers, body
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            last_exc = err
            if attempt + 1 < _RETRY_ATTEMPTS:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            raise NintendoConnectionError(f"Request to {url} failed: {err}") from err
    raise NintendoConnectionError(f"Request to {url} failed: {last_exc}")


class NxapiZncaClient:
    """Async client for nxapi-auth + nxapi-znca-api (/f, /encrypt-request, /decrypt-response)."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session
        self._token_lock = asyncio.Lock()
        self._access_token: str | None = None
        self._token_expires_at: float = 0.0
        self._refresh_token: str | None = None
        self._token_endpoint: str | None = None
        self._auth_issuer: str | None = None
        self._znca_version: str = ZNCA_FALLBACK_VERSION
        self._znca_version_fetched_at: float = 0.0

    async def async_get_znca_version(self, force_refresh: bool = False) -> str:
        """Fetch the active Android NSO app version from nxapi-znca-api."""
        now = time.monotonic()
        if not force_refresh and (now - self._znca_version_fetched_at) < 21600:
            return self._znca_version

        try:
            status, _, raw = await _request_with_retry(
                self._session,
                "GET",
                f"{NXAPI_ZNCA_BASE_URL}/config",
                headers={
                    "Accept": "application/json",
                    "User-Agent": NXAPI_USER_AGENT,
                },
            )
            if status == 200:
                cfg = json.loads(raw.decode("utf-8"))
                ver = cfg.get("nso_version")
                if not ver and isinstance(cfg.get("versions"), list):
                    for item in cfg["versions"]:
                        if item.get("platform") == ZNCA_PLATFORM and item.get("version"):
                            ver = item["version"]
                            break
                if isinstance(ver, str) and ver.strip():
                    self._znca_version = ver.strip()
                    self._znca_version_fetched_at = now
                    _LOGGER.debug("Using NSO znca_version=%s", self._znca_version)
        except (NintendoConnectionError, ValueError, KeyError) as err:
            _LOGGER.warning(
                "Could not refresh znca version (falling back to %s): %s",
                self._znca_version,
                err,
            )
        return self._znca_version

    async def _discover_auth_endpoints(self) -> tuple[str, str]:
        if self._token_endpoint and self._auth_issuer:
            return self._token_endpoint, self._auth_issuer

        try:
            status, _, raw = await _request_with_retry(
                self._session,
                "GET",
                NXAPI_PROTECTED_RESOURCE_URL,
                headers={"Accept": "application/json", "User-Agent": NXAPI_USER_AGENT},
            )
            if status == 200:
                res_meta = json.loads(raw.decode("utf-8"))
                servers = res_meta.get("authorization_servers") or []
                if servers:
                    auth_origin = str(servers[0]).rstrip("/")
                    as_status, _, as_raw = await _request_with_retry(
                        self._session,
                        "GET",
                        f"{auth_origin}/.well-known/oauth-authorization-server",
                        headers={
                            "Accept": "application/json",
                            "User-Agent": NXAPI_USER_AGENT,
                        },
                    )
                    if as_status == 200:
                        as_meta = json.loads(as_raw.decode("utf-8"))
                        if as_meta.get("token_endpoint") and as_meta.get("issuer"):
                            self._token_endpoint = str(as_meta["token_endpoint"])
                            self._auth_issuer = str(as_meta["issuer"])
                            return self._token_endpoint, self._auth_issuer
        except (NintendoConnectionError, ValueError, KeyError) as err:
            _LOGGER.debug("nxapi OAuth discovery fallback due to: %s", err)

        self._token_endpoint = NXAPI_AUTH_TOKEN_ENDPOINT_FALLBACK
        self._auth_issuer = NXAPI_AUTH_ISSUER_FALLBACK
        return self._token_endpoint, self._auth_issuer

    @staticmethod
    def _build_client_assertion(aud: str) -> str:
        """Build HS256 client_assertion JWT matching nxapi CLI format."""
        now = int(time.time())
        meta = bytearray(22)
        meta[1:21] = bytes.fromhex(NXAPI_GIT_REVISION)[:20]
        meta[21] |= 1  # dev build flag (non-release npm package)

        header = {"alg": "HS256", "typ": "JWT"}
        payload = {
            "typ": "client_assertion",
            "iss": NXAPI_CLI_CLIENT_ID,
            "aud": aud,
            "exp": now + 300,
            "iat": now,
            "nxapi": base64.b64encode(bytes(meta)).decode("ascii"),
        }
        sign_input = (
            _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
            + "."
            + _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        )
        sig = hmac.new(bytes(32), sign_input.encode("ascii"), hashlib.sha256).digest()
        return f"{sign_input}.{_b64url_encode(sig)}"

    async def async_get_bearer_token(self, force_refresh: bool = False) -> str:
        """Obtain or return a cached Bearer token for nxapi-znca-api."""
        now = time.monotonic()
        if not force_refresh and self._access_token and now < (self._token_expires_at - 60):
            return self._access_token

        async with self._token_lock:
            now = time.monotonic()
            if not force_refresh and self._access_token and now < (self._token_expires_at - 60):
                return self._access_token

            token_endpoint, issuer = await self._discover_auth_endpoints()
            assertion = self._build_client_assertion(issuer)

            use_refresh = bool(self._refresh_token and not force_refresh)
            for _ in range(2):
                form: dict[str, str] = {
                    "client_assertion_type": (
                        "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
                    ),
                    "client_assertion": assertion,
                }
                if use_refresh and self._refresh_token:
                    form["grant_type"] = "refresh_token"
                    form["refresh_token"] = self._refresh_token
                else:
                    form["grant_type"] = "client_credentials"
                    form["scope"] = NXAPI_AUTH_SCOPE

                status, _, raw = await _request_with_retry(
                    self._session,
                    "POST",
                    token_endpoint,
                    data=form,
                    headers={
                        "Accept": "application/json",
                        "User-Agent": NXAPI_USER_AGENT,
                    },
                )
                try:
                    data = json.loads(raw.decode("utf-8"))
                except ValueError as err:
                    raise NintendoConnectionError(
                        f"nxapi-auth returned invalid JSON (HTTP {status})"
                    ) from err

                if status == 200 and data.get("access_token"):
                    self._access_token = str(data["access_token"])
                    expires_in = int(data.get("expires_in") or 900)
                    self._token_expires_at = time.monotonic() + expires_in
                    if data.get("refresh_token"):
                        self._refresh_token = str(data["refresh_token"])
                    return self._access_token

                if use_refresh and data.get("error") == "invalid_grant":
                    self._refresh_token = None
                    use_refresh = False
                    continue

                err_msg = data.get("error_description") or data.get("error") or f"HTTP {status}"
                raise NintendoConnectionError(f"nxapi-auth failed: {err_msg}")

        raise NintendoConnectionError("nxapi-auth token acquisition failed")

    def _base_headers(self, bearer: str, version: str, accept: str) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": accept,
            "User-Agent": NXAPI_USER_AGENT,
            "X-znca-Client-Version": ZNCA_API_COMPATIBILITY_VERSION,
            "X-znca-Platform": ZNCA_PLATFORM,
            "X-znca-Version": version,
            "Authorization": f"Bearer {bearer}",
        }

    async def _post_znca(
        self,
        endpoint: str,
        payload: dict[str, Any],
        accept: str = "application/json",
        version: str | None = None,
    ) -> tuple[int, bytes]:
        ver = version or await self.async_get_znca_version()
        for attempt in range(2):
            bearer = await self.async_get_bearer_token(force_refresh=(attempt > 0))
            status, _, raw = await _request_with_retry(
                self._session,
                "POST",
                f"{NXAPI_ZNCA_BASE_URL}/{endpoint}",
                json=payload,
                headers=self._base_headers(bearer, ver, accept),
            )
            if status != 200 and attempt == 0:
                try:
                    err_data = json.loads(raw.decode("utf-8"))
                    if err_data.get("error") == "invalid_token":
                        self._access_token = None
                        continue
                except ValueError:
                    pass
            return status, raw
        raise NintendoConnectionError(f"znca-api /{endpoint} failed")

    async def async_gen_f(
        self,
        token: str,
        hash_method: int,
        user: dict[str, str],
        encrypt_token_request: dict[str, Any] | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        """Generate NSO f-parameter (and optionally encrypted /v4/Account/Login body)."""
        payload: dict[str, Any] = {
            "hash_method": str(hash_method),
            "token": token,
            **user,
        }
        if encrypt_token_request is not None:
            payload["encrypt_token_request"] = encrypt_token_request

        status, raw = await self._post_znca("f", payload, "application/json", version)
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError as err:
            raise NintendoConnectionError(
                f"znca-api /f returned non-JSON (HTTP {status})"
            ) from err

        if status != 200 or "error" in data:
            msg = data.get("error_message") or data.get("error_description") or data.get("error") or f"HTTP {status}"
            raise NintendoConnectionError(f"znca-api /f error: {msg}")
        return data

    async def async_encrypt_request(
        self,
        url: str,
        coral_token: str | None,
        body_json: str,
        version: str | None = None,
    ) -> bytes:
        """Encrypt a Coral v4 request body."""
        payload = {
            "url": url,
            "token": coral_token,
            "data": body_json,
        }
        status, raw = await self._post_znca(
            "encrypt-request", payload, "application/json", version
        )
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError as err:
            raise NintendoConnectionError(
                f"znca-api /encrypt-request returned non-JSON (HTTP {status})"
            ) from err

        if status != 200 or not data.get("data"):
            msg = data.get("error_message") or data.get("error") or f"HTTP {status}"
            raise NintendoConnectionError(f"znca-api /encrypt-request error: {msg}")

        return _b64url_decode(str(data["data"]))

    async def async_decrypt_response(
        self, raw_bytes: bytes, version: str | None = None
    ) -> str:
        """Decrypt a Coral v4 binary response into plaintext JSON string."""
        payload = {
            "data": base64.b64encode(raw_bytes).decode("ascii"),
        }
        status, raw = await self._post_znca(
            "decrypt-response", payload, "text/plain", version
        )
        text = raw.decode("utf-8", errors="replace")
        if status != 200:
            raise NintendoConnectionError(
                f"znca-api /decrypt-response error (HTTP {status}): {text[:200]}"
            )
        return text


class NintendoSwitchOnlineClient:
    """High-level async client for Nintendo Switch Online Coral v4 API."""

    def __init__(self, session_token: str | None = None) -> None:
        connector = aiohttp.TCPConnector(family=socket.AF_INET, limit=10)
        self._session = aiohttp.ClientSession(
            connector=connector,
            timeout=_HTTP_TIMEOUT,
        )
        self._znca = NxapiZncaClient(self._session)
        self._login_lock = asyncio.Lock()

        self._session_token: str | None = session_token
        self._coral_token: str | None = None
        self._coral_expires_at: float = 0.0
        self._coral_user_id: int | None = None
        self._nsa_id: str | None = None
        self._language: str = "zh-CN"
        self._znca_version: str = ZNCA_FALLBACK_VERSION

    @property
    def session_token(self) -> str | None:
        return self._session_token

    async def async_close(self) -> None:
        if not self._session.closed:
            await self._session.close()

    async def async_exchange_session_token(
        self, session_token_code: str, code_verifier: str
    ) -> str:
        """Exchange one-time session_token_code + PKCE verifier for permanent session_token."""
        status, _, raw = await _request_with_retry(
            self._session,
            "POST",
            NA_SESSION_TOKEN_URL,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "User-Agent": "NASDKAPI; Android",
            },
            data={
                "client_id": ZNCA_CLIENT_ID,
                "session_token_code": session_token_code,
                "session_token_code_verifier": code_verifier,
            },
        )
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError as err:
            raise NintendoConnectionError(
                f"Nintendo session_token returned invalid JSON (HTTP {status})"
            ) from err

        if status != 200 or "error" in data or "errorCode" in data:
            msg = (
                data.get("error_description")
                or data.get("detail")
                or data.get("error")
                or f"HTTP {status}"
            )
            raise NintendoAuthError(f"Failed to exchange session token: {msg}")

        token = data.get("session_token")
        if not token:
            raise NintendoAuthError("No session_token in Nintendo response")
        self._session_token = str(token)
        return self._session_token

    async def _get_na_token(self) -> dict[str, Any]:
        if not self._session_token:
            raise NintendoAuthError("No session_token configured")
        status, _, raw = await _request_with_retry(
            self._session,
            "POST",
            NA_TOKEN_URL,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 8.0.0)",
            },
            json={
                "client_id": ZNCA_CLIENT_ID,
                "session_token": self._session_token,
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer-session-token",
            },
        )
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError as err:
            raise NintendoConnectionError(
                f"Nintendo token endpoint returned invalid JSON (HTTP {status})"
            ) from err

        if status != 200 or "error" in data or "errorCode" in data:
            msg = (
                data.get("error_description")
                or data.get("detail")
                or data.get("error")
                or f"HTTP {status}"
            )
            if status in (400, 401, 403) or data.get("error") == "invalid_grant":
                raise NintendoAuthError(f"Nintendo session token rejected: {msg}")
            raise NintendoConnectionError(f"Nintendo token error: {msg}")
        return data

    async def _get_na_user(self, access_token: str) -> dict[str, Any]:
        status, _, raw = await _request_with_retry(
            self._session,
            "GET",
            NA_USER_ME_URL,
            headers={
                "Accept-Language": "zh-CN",
                "User-Agent": "NASDKAPI; Android",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {access_token}",
            },
        )
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError as err:
            raise NintendoConnectionError(
                f"Nintendo user endpoint returned invalid JSON (HTTP {status})"
            ) from err

        if status != 200 or "errorCode" in data:
            msg = data.get("detail") or f"HTTP {status}"
            if status in (401, 403):
                raise NintendoAuthError(f"Nintendo user auth failed: {msg}")
            raise NintendoConnectionError(f"Nintendo user info failed: {msg}")
        return data

    def _coral_user_agent(self) -> str:
        return (
            f"com.nintendo.znca/{self._znca_version}"
            f"({ZNCA_PLATFORM}/{ZNCA_PLATFORM_VERSION})"
        )

    async def _decode_coral_response(self, raw: bytes) -> dict[str, Any]:
        """Decode either plaintext JSON or encrypted Coral v4 binary payload."""
        stripped = raw.lstrip()
        if stripped.startswith(b"{"):
            try:
                return json.loads(stripped.decode("utf-8"))
            except ValueError:
                pass
        decrypted = await self._znca.async_decrypt_response(raw, self._znca_version)
        try:
            return json.loads(decrypted)
        except ValueError as err:
            raise NintendoConnectionError(
                f"Decrypted Coral response is not valid JSON: {decrypted[:160]}"
            ) from err

    async def async_login(self, force_version_refresh: bool = False) -> SelfUserInfo:
        """Complete full Nintendo Switch Online /v4/Account/Login handshake."""
        async with self._login_lock:
            return await self._async_login_unlocked(force_version_refresh)

    async def _async_login_unlocked(
        self, force_version_refresh: bool = False
    ) -> SelfUserInfo:
        na_token = await self._get_na_token()
        na_user = await self._get_na_user(na_token["access_token"])
        self._language = str(na_user.get("language") or "zh-CN")

        for attempt in range(2):
            self._znca_version = await self._znca.async_get_znca_version(
                force_refresh=(force_version_refresh or attempt > 0)
            )
            login_url = f"{ZNC_BASE_URL}/v4/Account/Login"
            parameter: dict[str, Any] = {
                "naIdToken": na_token["id_token"],
                "language": self._language,
                "timestamp": 0,
                "requestId": "",
                "f": "",
            }
            f_data = await self._znca.async_gen_f(
                token=na_token["id_token"],
                hash_method=1,
                user={"na_id": str(na_user["id"])},
                encrypt_token_request={
                    "url": login_url,
                    "parameter": parameter,
                },
                version=self._znca_version,
            )

            if f_data.get("encrypted_token_request"):
                body_bytes = _b64_decode(str(f_data["encrypted_token_request"]))
            else:
                parameter["timestamp"] = f_data["timestamp"]
                parameter["requestId"] = f_data["request_id"]
                parameter["f"] = f_data["f"]
                body_bytes = await self._znca.async_encrypt_request(
                    url=login_url,
                    coral_token=None,
                    body_json=json.dumps({"parameter": parameter}, separators=(",", ":")),
                    version=self._znca_version,
                )

            status, _, raw = await _request_with_retry(
                self._session,
                "POST",
                login_url,
                headers={
                    "X-Platform": ZNCA_PLATFORM,
                    "X-ProductVersion": self._znca_version,
                    "Content-Type": "application/octet-stream",
                    "Accept": "application/octet-stream,application/json",
                    "User-Agent": self._coral_user_agent(),
                },
                data=body_bytes,
            )
            if status != 200:
                raise NintendoConnectionError(
                    f"Coral /v4/Account/Login HTTP {status}"
                )

            data = await self._decode_coral_response(raw)
            coral_status = data.get("status")
            if coral_status == CORAL_STATUS_UPGRADE_REQUIRED and attempt == 0:
                _LOGGER.warning("Coral returned UPGRADE_REQUIRED; refreshing NSO version")
                continue
            if coral_status == CORAL_STATUS_NSA_NOT_LINKED:
                raise NintendoNoNsaError(
                    "This Nintendo Account is not linked to a Nintendo Switch user"
                )
            if coral_status != CORAL_STATUS_OK:
                msg = data.get("errorMessage") or f"Coral status {coral_status}"
                if coral_status in (CORAL_STATUS_INVALID_TOKEN, CORAL_STATUS_TOKEN_EXPIRED):
                    raise NintendoAuthError(f"Coral login rejected: {msg}")
                raise NintendoConnectionError(f"Coral login error: {msg}")

            result = data["result"]
            cred = result["webApiServerCredential"]
            user = result["user"]
            self._coral_token = str(cred["accessToken"])
            self._coral_expires_at = time.monotonic() + int(cred.get("expiresIn") or 7200)
            self._coral_user_id = int(user["id"])
            self._nsa_id = str(user["nsaId"])

            return self._parse_self_user(user)

        raise NintendoConnectionError("Coral login failed after version refresh")

    @staticmethod
    def _parse_self_user(user: dict[str, Any]) -> SelfUserInfo:
        links = user.get("links") if isinstance(user.get("links"), dict) else {}
        fc_obj = links.get("friendCode") if isinstance(links.get("friendCode"), dict) else {}
        friend_code = fc_obj.get("id") or None
        return SelfUserInfo(
            user_id=int(user["id"]),
            nsa_id=str(user["nsaId"]),
            name=str(user.get("name") or "Nintendo Switch"),
            image_uri=user.get("imageUri") or None,
            friend_code=str(friend_code) if friend_code else None,
            presence=_parse_presence(user.get("presence")),
        )

    async def _ensure_logged_in(self) -> None:
        if (
            self._coral_token
            and self._coral_user_id is not None
            and time.monotonic() < (self._coral_expires_at - 120)
        ):
            return
        await self.async_login()

    async def async_coral_call(
        self,
        path: str,
        parameter: dict[str, Any],
        *,
        add_platform: bool = False,
        add_product_version: bool = False,
    ) -> Any:
        """Make an encrypted Coral v4 POST call with auto token refresh."""
        await self._ensure_logged_in()

        for attempt in range(2):
            url = f"{ZNC_BASE_URL}{path}"
            body_json = json.dumps({"parameter": parameter}, separators=(",", ":"))
            encrypted_body = await self._znca.async_encrypt_request(
                url=url,
                coral_token=self._coral_token,
                body_json=body_json,
                version=self._znca_version,
            )

            headers = {
                "Content-Type": "application/octet-stream",
                "Accept": "application/octet-stream,application/json",
                "Accept-Language": self._language or "zh-CN",
                "User-Agent": self._coral_user_agent(),
                "Authorization": f"Bearer {self._coral_token}",
                "Pragma": "no-cache",
                "Cache-Control": "no-cache",
            }
            if add_platform:
                headers["X-Platform"] = ZNCA_PLATFORM
            if add_product_version:
                headers["X-ProductVersion"] = self._znca_version

            status, _, raw = await _request_with_retry(
                self._session,
                "POST",
                url,
                headers=headers,
                data=encrypted_body,
            )
            if status != 200:
                raise NintendoConnectionError(f"Coral {path} returned HTTP {status}")

            data = await self._decode_coral_response(raw)
            coral_status = data.get("status")

            if (
                coral_status in (CORAL_STATUS_TOKEN_EXPIRED, CORAL_STATUS_INVALID_TOKEN)
                and attempt == 0
            ):
                _LOGGER.debug("Coral token expired on %s; re-authenticating", path)
                await self.async_login()
                continue

            if coral_status == CORAL_STATUS_UPGRADE_REQUIRED and attempt == 0:
                _LOGGER.warning("Coral UPGRADE_REQUIRED on %s; refreshing version", path)
                await self.async_login(force_version_refresh=True)
                continue

            if coral_status != CORAL_STATUS_OK:
                msg = data.get("errorMessage") or f"Coral status {coral_status}"
                raise NintendoConnectionError(f"Coral {path} error: {msg}")

            return data.get("result")

        raise NintendoConnectionError(f"Coral {path} failed after token refresh")

    async def async_get_snapshot(self) -> NintendoSnapshot:
        """Poll self profile/presence, friends list, and optional own play log."""
        await self._ensure_logged_in()

        self_raw = await self.async_coral_call(
            "/v4/User/ShowSelf",
            {"id": self._coral_user_id},
        )
        self_user = self._parse_self_user(self_raw)

        friends_raw = await self.async_coral_call(
            "/v4/Friend/List",
            {},
            add_platform=True,
        )
        friends: list[FriendInfo] = []
        raw_list = (
            friends_raw.get("friends", [])
            if isinstance(friends_raw, dict)
            else []
        )
        for item in raw_list:
            if not isinstance(item, dict) or not item.get("nsaId"):
                continue
            friends.append(
                FriendInfo(
                    user_id=int(item.get("id") or 0),
                    nsa_id=str(item["nsaId"]),
                    name=str(item.get("name") or item["nsaId"]),
                    image_uri=item.get("imageUri") or None,
                    is_favorite=bool(item.get("isFavoriteFriend")),
                    note=item.get("note") or None,
                    presence=_parse_presence(item.get("presence")),
                )
            )
        friends.sort(
            key=lambda f: (
                0 if f.is_online else 1,
                0 if f.is_favorite else 1,
                f.name.lower(),
            )
        )

        # Own play log is best-effort (never fail the whole poll if restricted)
        play_log: list[GameInfo] = []
        if self._nsa_id:
            try:
                log_raw = await self.async_coral_call(
                    "/v4/User/PlayLog/Show",
                    {"nsaId": self._nsa_id},
                )
                if isinstance(log_raw, list):
                    for g in log_raw[:20]:
                        parsed_game = _parse_game(g)
                        if parsed_game:
                            play_log.append(parsed_game)
            except NintendoError as err:
                _LOGGER.debug("PlayLog fetch skipped: %s", err)

        return NintendoSnapshot(
            user=self_user,
            friends=friends,
            play_log=play_log,
            znca_version=self._znca_version,
        )
