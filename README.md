# Nintendo Switch Online for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.12%2B-blue.svg)](https://www.home-assistant.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A lightweight, pure-async Home Assistant custom integration for **Nintendo Switch Online** (Nintendo Switch & Nintendo Switch 2), built natively on the modern **NSO 3.6.0+ / Coral v4** encrypted API protocol.

轻量级、纯异步的 Home Assistant **Nintendo Switch Online** 自定义集成，原生适配新版 **NSO 3.6.0+ / Coral v4** 加密协议，支持 Switch 与 Switch 2。

---

## Features / 特性

- **Modern NSO 3.6.0+ / Coral v4 Protocol**: Replaces legacy `nso-api` / `imink` integrations that broke after Nintendo switched Coral endpoints to encrypted v4 requests. Automatically detects the latest NSO app version via `nxapi-znca-api` and refreshes expired tokens transparently.
- **Zero External Dependencies**: Uses only Python stdlib + Home Assistant's built-in `aiohttp` (`requirements: []`), with IPv4 preference and automatic transient retry.
- **Zero Startup Blocking**: Uses `EVENT_HOMEASSISTANT_STARTED` deferred setup so cloud API calls never slow down or block Home Assistant boot.
- **Rich Entities**:
  - **Status Sensor** (`playing` / `online` / `inactive` / `offline`, with friend code, console platform `Nintendo Switch` / `Nintendo Switch 2`, current game, cover image, online friends summary, and recent games)
  - **Current Game Sensor** (currently played title, HD cover art, total playtime in hours)
  - **Online Friends Count Sensor** (online friend count + full friends details in attributes)
  - **Recent Play Log Sensor** (top 20 recently played games with HD covers & playtime hours via `/v4/User/PlayLog/Show`)
  - **Self Online Binary Sensor** & **Per-Friend Online Binary Sensors** (dynamically discovers new friends; toggleable in Options)
- **Full UI Flow**: Bilingual Chinese (`zh-Hans`) & English UI, PKCE OAuth login flow, automatic Reauth flow, and Options flow (custom polling interval 60s–1800s & per-friend sensor toggle).

---

## Installation / 安装方式

### Option 1: HACS (Recommended / 推荐)

1. Open **HACS** in Home Assistant → click the top-right menu (`⋮`) → **Custom repositories / 自定义存储库**.
2. Add repository URL: `https://github.com/84xiaodu/ha-nintendo-switch-online`
3. Category: **Integration / 集成**.
4. Download **Nintendo Switch Online** and restart Home Assistant.

### Option 2: Manual / 手动安装

1. Copy `custom_components/nintendo_switch` into your Home Assistant `/config/custom_components/` directory.
2. Restart Home Assistant.

---

## Configuration / 配置登录

1. Go to **Settings → Devices & Services → Add Integration** (**设置 → 设备与服务 → 添加集成**).
2. Search for **Nintendo Switch Online**.
3. Click the generated **Nintendo Account Login** link in the dialog and sign in.
4. Right-click (or long-press on mobile) the red **Select this person / 选择此人** button and copy the link address (starts with `npf71b963c1b7b6d119://auth#...`).
5. Paste the full link into the input box and submit.

> **Note**: Each login link is bound to the current PKCE session (`state` + `code_verifier`) and expires in 10 minutes. Always use the link from the currently open dialog.

---

## Entities Created / 生成的实体

| Entity | Type | Description |
| --- | --- | --- |
| `sensor.<account>_status` | `sensor` (`enum`) | Presence state (`playing` / `online` / `inactive` / `offline`) + rich profile & friends attributes |
| `sensor.<account>_current_game` | `sensor` | Currently played game name, HD cover (`entity_picture`), playtime hours |
| `sensor.<account>_online_friends` | `sensor` | Number of currently online friends + detailed friend list |
| `sensor.<account>_play_log` | `sensor` | Most recently played game + up to 20 recent titles with covers and hours |
| `binary_sensor.<account>_online` | `binary_sensor` | `on` when playing or online on Switch / Switch 2 |
| `binary_sensor.<account>_<friend>` | `binary_sensor` | Per-friend online status, current game, cover art, and playtime (optional) |

---

## Privacy & Security / 隐私说明

- Your Nintendo Account `session_token` is stored locally inside Home Assistant's encrypted/protected config entry storage (`.storage/core.config_entries`) and is **only** sent to `accounts.nintendo.com`.
- Request/response encryption and NSO `f`-parameter generation use the public community [nxapi-znca-api](https://github.com/samuelthomas2774/nxapi-znca-api) service (only the short-lived Coral token/ID token and encrypted request envelopes are sent as required by the NSO v4 protocol, never your Nintendo password or `session_token`).
- Please keep polling intervals reasonable (default `120s`, minimum `60s`) to respect Nintendo and community API rate limits.

---

## Acknowledgements / 致谢

- Protocol research and public `nxapi-znca-api` service by [samuelthomas2774/nxapi](https://github.com/samuelthomas2774/nxapi).
- Nintendo, Nintendo Switch, and Nintendo Switch Online are trademarks of Nintendo Co., Ltd. This project is an unofficial community integration and is not affiliated with Nintendo.
