# Mammotion Mower — LoxBerry plugin

Bring your **Mammotion robot mower** (Luba, Luba 2, Yuka and similar) into a
Loxone Miniserver. The plugin logs into the Mammotion cloud with PyMammotion,
keeps a live state stream open, and publishes every datapoint to the
LoxBerry MQTT broker. From the other direction it accepts commands on a set
of MQTT topics so Loxone can start / pause / cancel jobs and send the mower
back to its dock.

![LoxBerry](https://img.shields.io/badge/LoxBerry-3.0%2B-green)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)
![Version](https://img.shields.io/badge/version-1.1.0-orange)

## What it does

- **Monitoring** — battery, work progress, blade height, RSSI, RTK satellites,
  position, maintenance counters, error code, charge state and more, all
  published as retained MQTT topics that the LoxBerry MQTT Gateway picks up
  automatically and surfaces in the Miniserver as Virtual Inputs.
- **Control** — Loxone can publish to `mammotion/<device>/set/<command>` to
  start a task, pause/resume, cancel, return to dock, leave dock, sync maps,
  reboot, and emergency-nudge the mower.
- **Zero-config MQTT** — uses the built-in LoxBerry MQTT broker (auto-
  discovered from `general.json`) and auto-registers the topic prefix with the
  built-in MQTT Gateway. No manual subscription step.
- **Actionable failure reporting** — the status page says in plain words what
  is wrong and shows the most recent `ERROR` line from the daemon log, so you
  can see why the daemon stopped without SSH-ing into the LoxBerry. The same information is mirrored
  on MQTT as `mammotion/_status` (`online` / `offline` / `error` /
  `auth_failed`) and `mammotion/_last_error`.

The plugin uses [PyMammotion](https://github.com/mikey0000/PyMammotion) — the
same library that powers the
[Mammotion Home Assistant integration](https://github.com/mikey0000/Mammotion-HA).
PyMammotion is unofficial; Mammotion's Terms of Service prohibit unofficial
API access, so use at your own risk.

## Screenshots

### MQTT Gateway → Loxone Virtual Inputs

End-to-end proof that mower state actually arrives at the Loxone Miniserver as
Virtual Inputs via the built-in MQTT Gateway — no manual subscription step:

![MQTT Gateway — mammotion topics flowing as Virtual Inputs](screenshots/01-mqtt-gateway-incoming-overview.png)

The Gateway lists plugin-wide health (`mammotion/_status`, `_device_count`,
`_last_poll_epoch`) and per-device datapoints (`activity_mode`, `area_m2`,
`battery_percent`, `blade_height_mm`, `_last_update_epoch`, …). All rows are
*OK* — the plugin's `mqtt_subscriptions.cfg` registers `mammotion/#`
automatically and `mqttgateway.pl` picks it up via inotify.

### Status page

What the mower is doing right now: state, battery, progress, remaining time,
connection and blade hours, with buttons to pause, resume, start or send it
home. The page refreshes itself. *Values for Loxone* lists every topic of the
mower with its current value.

![Status page with the mower on the lawn](screenshots/02-status.png)

### Garden

Search for your address or paste coordinates, tap the corners of the lawn and
place the charging station. The status page then shows your garden instead of a
sketch. The mowed part follows the reported progress in percent; it is not the
route the mower has driven.

![Garden page with the lawn drawn on the map](screenshots/03-garden.png)

### Settings

The recommended pattern is a *secondary* Mammotion account with the mower
*shared* to it, so the phone app keeps working without being logged out by the
daemon. The built-in LoxBerry broker is discovered automatically.
**App-Version fingerprint** mimics a Mammotion-HA release; bump it if Mammotion
later changes its allowlist (see [PyMammotion #137](https://github.com/mikey0000/PyMammotion/issues/137)).

![Settings page](screenshots/04-settings.png)

## Requirements

- LoxBerry 3.0 or newer.
- A Mammotion account with at least one mower bound to it.
- **Recommended:** create a *secondary* Mammotion account and share the mower
  to it. The Mammotion phone app and the daemon cannot stay logged in at the
  same time on the same account — they will kick each other out.
- Outbound internet access from LoxBerry to:
  - `*.mammotion.com` and the Aliyun IoT MQTT endpoint (for the mower link)
  - `github.com` (for the one-time Python 3.13 download — see below)
- **Python 3.13 or newer** at install time. The tested PyMammotion 0.12.0
  requires Python 3.13. LoxBerry 3.x ships Python **3.11**.
  The plugin's `postinstall.sh` detects this and **downloads a standalone
  Python 3.13** (≈30 MB) from
  [astral-sh/python-build-standalone](https://github.com/astral-sh/python-build-standalone)
  into `/opt/loxberry/data/plugins/mammotion-mower/python-standalone/`. No
  system changes; the standalone interpreter is used only by this plugin's
  venv. Supported architectures: `x86_64-linux` and `aarch64-linux`
  (Raspberry Pi 4/5 with the **64-bit** Pi OS). 32-bit Pi OS (`armv7l`) is
  **not supported**.

## Installation

1. Download `mammotion-mower-1.1.0.zip` from
   [GitHub Releases](https://github.com/jovd83/LoxBerry-Plugin-mammotion-mower/releases).
2. Open the LoxBerry web UI → *Plugin Install*.
3. Upload the ZIP and confirm with the SecurePIN.
4. Wait for the install to finish (allow **3–6 minutes the first time**) —
   the `postinstall.sh` script:
   - Downloads a standalone Python 3.13 build (~30 MB) into
     `/opt/loxberry/data/plugins/mammotion-mower/python-standalone/`,
     because LoxBerry's system Python (3.11) is too old.
   - Creates a venv at `/opt/loxberry/data/plugins/mammotion-mower/venv`.
   - Installs the bundled PyMammotion `0.12.0+loxberry.1` build, `packaging`
     and `paho-mqtt`, then verifies the client and dependency isolation.
5. Open *Plugins → Mammotion Mower*, tick **Enabled**, enter your account
   email + password, click **Save and restart service**.

The daemon will soft-exit with a clear log line if either *Enabled* is off or
credentials are missing, so the plugin never logs noisy errors during install.

Upgrades preserve your account and settings, stop the old daemon and restart
the new one when enabled. The temporary backup is private and deleted after
restoration. Uninstalling stops the daemon, including if its pidfile is missing.
See [CHANGELOG.md](CHANGELOG.md) for contributor credits and behavior changes.

Version 1.1.0 uses a local PyMammotion build with Python's standard JSON backend
and no Pillow or WebRTC dependency in the plugin runtime. This removes five
upstream dependency advisories. Cloud and command logic is retained. The build
source, license, checksums and compatibility limits are documented in
[third_party/pymammotion/README.md](third_party/pymammotion/README.md).

## Configuration

| Setting | Description | Default |
|---|---|---|
| Enabled | Master switch — daemon soft-exits when off | off |
| Account email | Mammotion login (secondary/shared account recommended) | — |
| Account password | Stored plaintext in `default.json` mode 0600 | — |
| Poll interval | Floor between MQTT snapshot publishes (state arrives live regardless) | 60 s |
| Use built-in MQTT | Read broker host/port/user/pass from LoxBerry `general.json` | on |
| Topic prefix | Root for all MQTT topics | `mammotion` |
| Auto-register Gateway sub | Write `mqtt_subscriptions.cfg` so Gateway picks up `<prefix>/#` | on |
| Enable commands | Subscribe to `<prefix>/<device>/set/<command>` | on |
| Command topic suffix | Middle segment of command topics | `set` |
| App-Version fingerprint | Sent to Mammotion as `App-Version: HA,2.<value>`. Mammotion's server rejects any other format with the misleading *Account or password mismatch* error. Bump to the latest [Mammotion-HA release tag](https://github.com/mikey0000/Mammotion-HA/releases) (without the leading `v`) if Mammotion changes its allowlist. | `0.5.47` |
| Debug | DEBUG-level daemon logging | off |

### Map services

The *Garden* page is optional. Your browser loads the map only on that page
and, once a garden is saved, on the status page. The LoxBerry itself does not
contact these services.

| Service | Used for | Key in `config/default.json` to use another one |
|---|---|---|
| [OpenStreetMap](https://operations.osmfoundation.org/policies/tiles/) | Map | `map_tiles_url` |
| [basemap.at](https://basemap.at/en) | Aerial view, Austria only | `map_aerial_url` |
| [Photon](https://photon.komoot.io) | Address search, only when you press *Search* | `map_search_url` |

The tile addresses use the placeholders `{z}`, `{x}` and `{y}`. The outline of
the lawn is stored in the same file and is not sent anywhere, but the map
services can see which area you look at.

## MQTT topics published

For each mower the plugin publishes to `mammotion/<device>/...`. The
`<device>` segment is derived from the mower's name (e.g. `luba-xxxxxx`) with
non-`[A-Za-z0-9_.-]` characters mapped to `_`.

| Topic | Unit | Notes |
|---|---|---|
| `mammotion/_status` | `online` / `offline` / `error` / `auth_failed` | Plugin-wide LWT. `auth_failed` is published when Mammotion rejects the credentials or the App-Version fingerprint. |
| `mammotion/_last_error` | string | The most recent upstream error message (truncated to 240 chars), retained. Cleared on successful login. Useful for Loxone dashboards. |
| `mammotion/_device_count` | int | Number of mowers on the account |
| `mammotion/_last_poll_epoch` | unix s | Last successful poll cycle |
| `mammotion/<device>/battery_percent` | % | Main battery SOC |
| `mammotion/<device>/charge_state` | enum | 0 = idle, 1 = charging, … |
| `mammotion/<device>/activity_mode` | enum | sys_status; 0 = standby, 13 = mowing, 16 = updating, … |
| `mammotion/<device>/ble_rssi` | dBm | |
| `mammotion/<device>/wifi_rssi` | dBm | |
| `mammotion/<device>/mnet_rssi` | dBm | 4G/5G modem (Yuka mini) |
| `mammotion/<device>/connect_type` | enum | 0 = none, 1 = BLE, 2 = WiFi, 3 = 4G |
| `mammotion/<device>/gps_stars` | int | GPS satellites in view |
| `mammotion/<device>/l1_satellites` | int | RTK L1 satellites |
| `mammotion/<device>/l2_satellites` | int | RTK L2 satellites |
| `mammotion/<device>/positioning_mode` | enum | RTK fix status |
| `mammotion/<device>/area_m2` | m² | Area of the current task |
| `mammotion/<device>/progress_percent` | % | Progress through current task |
| `mammotion/<device>/tasks` | text | Names of tasks saved in the app, separated by commas |
| `mammotion/<device>/total_time_min` | minutes | Total time of current task |
| `mammotion/<device>/left_time_min` | minutes | Remaining time |
| `mammotion/<device>/mowing_speed_mps` | m/s | Current ground speed |
| `mammotion/<device>/blade_height_mm` | mm | Cutting height (Luba only) |
| `mammotion/<device>/maintenance_distance_m` | m | Since last blade change |
| `mammotion/<device>/maintenance_work_time_s` | s | Since last service |
| `mammotion/<device>/maintenance_bat_cycles` | int | Battery cycles |
| `mammotion/<device>/blade_used_time_s` | s | Time on current blades |
| `mammotion/<device>/blade_used_warn_time_s` | s | Warn-threshold |
| `mammotion/<device>/camera_brightness` | enum | Luba 2 / Yuka |
| `mammotion/<device>/visual_positioning_status` | enum | VIO state |
| `mammotion/<device>/rtk_latitude_deg` | ° | Live mower position |
| `mammotion/<device>/rtk_longitude_deg` | ° | Live mower position |
| `mammotion/<device>/position_type` | enum | GPS / RTK / VIO fused |
| `mammotion/<device>/device_name` | string | Device serial / name |
| `mammotion/<device>/online` | 0 / 1 | `0` while the Mammotion cloud reports the mower as offline |
| `mammotion/<device>/_last_update_epoch` | unix s | When the last data of this device came in. It stops while the mower is silent. |

## Commands accepted

Publish any non-empty payload (the command name is in the topic, not in the
body) to the simple trigger commands. `start_saved_task` requires a task name
or ID, and movement nudges require explicit JSON speed as described below:

```text
mammotion/<device>/set/<command>
```

| Command | What it does | Notes |
|---|---|---|
| `start_task` | Start the active job | Requires a plan to be set on the device |
| `start_saved_task` | Mow the zones in a saved app task | Payload: task name or plan ID; see below |
| `pause` | Pause the running job | |
| `resume` | Resume a paused job | |
| `cancel` | Cancel the running job | |
| `return_to_dock` | Send mower back to the charging dock | |
| `leave_dock` | Manual undock | |
| `sync_maps` | Re-fetch map / plan data from the device | |
| `restart_mower` | Reboot the mower (use sparingly) | |
| `move_forward` | Emergency nudge forward | JSON `{"speed":0.2}`; speed > 0 and <= 0.4 |
| `move_back` | Emergency nudge back | Same explicit JSON speed |
| `move_left` | Emergency nudge left | Same explicit JSON speed |
| `move_right` | Emergency nudge right | Same explicit JSON speed |

Unknown commands are logged and dropped — they never reach the cloud.
Retained commands that the broker repeats after a (re)connect are dropped, too,
so an old `start_task` cannot move the mower again.
Since 1.1.0, nudges supply the speed required by PyMammotion. Plain `1` triggers
are rejected for nudges; configure the explicit JSON payload deliberately.
MQTT actions use the client's user priority, so a running map or task sync
cannot silently delay them in the background queue. Transport failures are
logged; successful dispatch does not prove that a physical mower acted.

### Mow only some zones

1. Save a task in the Mammotion app containing the zones you want, for example
   `Front lawn`.
2. Read `mammotion/<device>/tasks` to see the saved task names.
3. Publish `Front lawn` to `mammotion/<device>/set/start_saved_task` as a
   non-retained message. The task's saved zones and mowing settings are used.

Names are matched without case sensitivity. Empty, unknown or duplicate names
are rejected. The plugin waits up to 15 seconds for a complete task list and
does not start if it remains incomplete. A newer command cancels a pending
start. After changing tasks in the app, send `sync_maps` to refresh them.

## Loxone Config

See [docs/LOXONE_CONFIG.md](docs/LOXONE_CONFIG.md) for step-by-step Virtual
Input and Virtual Output mapping examples.

## Logs

| File | What |
|---|---|
| `/opt/loxberry/log/plugins/mammotion-mower/mammotion-mower.log` | Daemon log (rotating, 2 MB × 3) |
| `/opt/loxberry/log/plugins/mammotion-mower/daemon-stderr.log` | Anything Python wrote to stderr |
| `/opt/loxberry/log/plugins/mammotion-mower/daemon-restart.log` | CGI restart hook output |

## Troubleshooting

| Problem | Check |
|---|---|
| Status page asks you to connect the account | Tick *Enabled* and enter both email + password |
| Status page says *The service is not running* and shows a log message | Read the message — it is the actual upstream error verbatim. The page pulls the most recent `ERROR`/`CRITICAL` line from `mammotion-mower.log` and is also published as `mammotion/_last_error` on MQTT. |
| *The service is not running*, but the pidfile still exists | Should be rare since v0.1.1 (the daemon cleans its own pidfile on every exit path via `atexit`). If you see it, the process was killed without running its handlers (e.g. `kill -9` or OOM). Click *Save and restart service*. |
| PyMammotion import fails, including `No module named packaging` | Upgrade to 1.1.0 or re-run the installed `postinstall.sh`. Use the exact venv interpreter printed in the error if repairing manually; installing into the system Python does not repair the plugin venv. |
| NumPy tries to compile on `armv7l` / 32-bit ARM | This plugin supports `aarch64` and `x86_64`. Use a 64-bit LoxBerry OS. Installing a compiler alone is not a supported 32-bit installation path. |
| No reports yet, but old zero values remain in MQTT | Older releases may have retained initial zeros. These remain until the first genuine device report replaces them. Check `online` and `_last_update_epoch`; `_last_poll_epoch` is daemon health only. |
| `SyntaxError: f-string: unmatched '('` in stderr | Plugin venv is using Python 3.11 instead of the bundled standalone 3.13. Run `rm -rf /opt/loxberry/data/plugins/mammotion-mower/venv /opt/loxberry/data/plugins/mammotion-mower/python-standalone` then `bash /opt/loxberry/data/system/install/mammotion-mower/postinstall.sh` to rebuild. |
| Postinstall download fails behind a proxy | Set `https_proxy` in `/etc/environment` before installing, or manually drop a python-build-standalone tarball into `/opt/loxberry/data/plugins/mammotion-mower/python-standalone/` and extract |
| Cloud login fails immediately | Wrong email/password, or the same account is logged into the phone app. Switch to a shared secondary account. |
| Internet is unavailable when LoxBerry starts | The daemon continues retrying network faults with increasing waits capped at five minutes. Errors are visible on MQTT after six failures and clear after login. Wrong passwords are never automatically retried; other server refusals stop after six attempts. |
| *Account or password mismatch* with **valid** credentials (works in the phone app) | Mammotion's server rejected the `App-Version` fingerprint, not the password. Open the plugin page → *Diagnostics* → set **App-Version fingerprint** to the latest [Mammotion-HA release tag](https://github.com/mikey0000/Mammotion-HA/releases) (e.g. `0.5.47`, without the leading `v`) and Save. Background: PyMammotion sends `App-Version: HA,2.<value>`; Mammotion's server only accepts strings that look like an official Mammotion-HA build. See [PyMammotion #137](https://github.com/mikey0000/PyMammotion/issues/137). |
| MQTT topics not visible in MQTT Gateway | Confirm *Auto-register* is on. Otherwise add `mammotion/#` manually in MQTT Gateway → *Subscriptions*. |
| No values in Loxone | MQTT Gateway → *Incoming Overview* must show the topics. Then convert each to a Virtual Input with the exact name shown. |
| Battery looks stuck | The poll loop falls back to 60 s — live state pushes are independent. Check `_last_update_epoch` per device. |

## Security notes

- Account credentials are stored in `config/default.json` with mode `0600`.
  Anyone with `loxberry` shell access on the LoxBerry can read them.
- Use a *secondary*, mower-shared Mammotion account so a leaked credential
  cannot also unlock the phone app.
- The plugin does not open any inbound TCP/UDP port. All cloud traffic is
  outbound to Mammotion / Aliyun.

## Disclaimer

This is an **unofficial** integration that uses a reverse-engineered API.
Mammotion's Terms of Service prohibit unofficial API access. The maintainers
of this plugin, of PyMammotion, and of the Mammotion HA integration are not
affiliated with Mammotion. Use at your own risk; Mammotion may break the API
at any time.

## License

Apache License 2.0. See [LICENSE](LICENSE).

The bundled local PyMammotion build and its modifications are GPL-3.0. Original
notices and source-rebuild instructions are included under
[third_party/pymammotion](third_party/pymammotion/README.md). Upstream:
<https://github.com/mikey0000/PyMammotion>.
