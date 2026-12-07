"""Constants for the custom Nintendo Switch Online integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "nintendo_switch"

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
]

CONF_SESSION_TOKEN = "session_token"
CONF_NSA_ID = "nsa_id"
CONF_NICKNAME = "nickname"
CONF_REDIRECT_URL = "redirect_url"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_CREATE_FRIEND_SENSORS = "create_friend_sensors"

DEFAULT_SCAN_INTERVAL = 120
MIN_SCAN_INTERVAL = 60
MAX_SCAN_INTERVAL = 1800
DEFAULT_CREATE_FRIEND_SENSORS = True

# Nintendo Switch Online (Coral) OAuth & API constants
ZNCA_CLIENT_ID = "71b963c1b7b6d119"
ZNCA_REDIRECT_URI = f"npf{ZNCA_CLIENT_ID}://auth"
ZNCA_OAUTH_SCOPE = "openid user user.birthday user.screenName"
ZNCA_PLATFORM = "Android"
ZNCA_PLATFORM_VERSION = "12"
ZNCA_FALLBACK_VERSION = "3.6.0"
ZNCA_API_COMPATIBILITY_VERSION = "d8fAZDPzwimzQ7c6"

NA_AUTHORIZE_URL = "https://accounts.nintendo.com/connect/1.0.0/authorize"
NA_SESSION_TOKEN_URL = "https://accounts.nintendo.com/connect/1.0.0/api/session_token"
NA_TOKEN_URL = "https://accounts.nintendo.com/connect/1.0.0/api/token"
NA_USER_ME_URL = "https://api.accounts.nintendo.com/2.0.0/users/me"
ZNC_BASE_URL = "https://api-lp1.znc.srv.nintendo.net"

# nxapi public znca-api & OAuth2 client assertion constants
NXAPI_ZNCA_BASE_URL = "https://nxapi-znca-api.fancy.org.uk/api/znca"
NXAPI_PROTECTED_RESOURCE_URL = (
    "https://nxapi-znca-api.fancy.org.uk/.well-known/oauth-protected-resource"
)
NXAPI_AUTH_ISSUER_FALLBACK = "https://nxapi-auth.fancy.org.uk"
NXAPI_AUTH_TOKEN_ENDPOINT_FALLBACK = "https://nxapi-auth.fancy.org.uk/api/oauth/token"
NXAPI_CLI_CLIENT_ID = "CKtknJ6HiH2AZIMw-x8ljw"
NXAPI_GIT_REVISION = "47c9d35d9d51d33e62dd6d3733b616e0ad31b02b"
NXAPI_AUTH_SCOPE = "ca:gf ca:er ca:dr"
NXAPI_USER_AGENT = "nxapi/1.6.1-47c9d35 (ha-nintendo-switch-custom/2.0.0)"

# Coral API status codes
CORAL_STATUS_OK = 0
CORAL_STATUS_INVALID_TOKEN = 9403
CORAL_STATUS_TOKEN_EXPIRED = 9404
CORAL_STATUS_NSA_NOT_LINKED = 9407
CORAL_STATUS_UPGRADE_REQUIRED = 9427

PRESENCE_ONLINE_STATES = frozenset({"ONLINE", "PLAYING"})

PLATFORM_NAMES: dict[int, str] = {
    1: "Nintendo Switch",
    2: "Nintendo Switch 2",
}
