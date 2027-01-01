# Changelog

All notable changes to this project will be documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Status page: state, battery, progress and remaining time of every mower with
  buttons for start, pause, resume, cancel and return to dock.
- Garden page: draw the lawn on a map or aerial view, shown on the status page.
- Web interface in English and German.

### Changed
- Settings page redesigned; it follows the LoxBerry themes and works on phones.
  The config file keeps its format.
- Requests from other websites can no longer change settings.

## [1.1.0] - 2027-01-01

### Added
- Start a saved Mammotion task by name or plan ID with `start_saved_task`,
  using the zones and settings saved in the app (#1, #12). Publish saved task
  names on `<prefix>/<device>/tasks`. Reject ambiguous, missing or incomplete
  task lists, and cancel a pending start when a newer command arrives.
- Regression tests for commands, authentication, MQTT reconnects, task
  selection, offline state, upgrade preservation and uninstall cleanup.

### Changed
- Use a reproducible local PyMammotion `0.12.0+loxberry.1` build based on the
  tested 0.12.0 API and require Python 3.13 or newer.
  Replace outdated plugin virtual environments during installation.
- `_last_update_epoch` now records incoming device data rather than each poll.
  Use `_last_poll_epoch` to monitor the daemon itself (#11).
- Stable and prerelease update descriptors point to the same install ZIP.

### Fixed
- Remove all five reported dependency advisories from the plugin runtime:
  use standard-library JSON instead of orjson, make Pillow rendering and the
  unused WebRTC package optional, and install neither optional extra. Preserve
  upstream licenses, source provenance and a reproducible build recipe.
  Verify the bundled wheel SHA256 and remove old vulnerable dependencies on
  upgrade. Dependency-advisory CI remains blocking without ignored findings.
- Make the bundled wheel reproducible across Windows and Linux Python
  runtimes: use stored members, fixed POSIX metadata and normalized source
  line endings. Archive compression no longer depends on the host's zlib.
- Use the quoted architecture list `aarch64,x86_64` supported by LoxBerry's
  installer (#3, #4). 32-bit ARM remains unsupported, as documented.
- Install the missing `packaging` dependency and verify that the actual
  `MammotionClient` imports; dependency installation errors no longer report
  success (#2, #6). Diagnostics use the running plugin interpreter.
- Restore plugin data ownership before upgrading, including environments
  repaired with root's pip, so LoxBerry can replace the old dependencies.
- Handle both PyMammotion authentication callback signatures and preserve
  `auth_failed` on shutdown. Route map sync and restart to supported APIs (#7).
- Supply the required nudge speed only with an explicit JSON payload, bounded
  to 0 < speed <= 0.4; legacy `1` triggers are rejected (#7).
- Preserve credentials and settings across upgrades with a private temporary
  backup, stop the old daemon, and restart enabled installations (#8).
- Stop the daemon on uninstall, including when its pidfile is missing (#9).
- Restore command subscriptions after MQTT reconnects and ignore replayed
  retained commands (#10).
- Read mower availability from the cloud handle and withhold unreported
  default zero values (#11).
- Dispatch MQTT actions with PyMammotion's user priority, so pause and saved
  tasks do not wait behind sync operations or expire in the background queue
  (#14). Transport failures are reported to the plugin log.
- Keep retrying startup connectivity failures with backoff capped at five
  minutes, while wrong passwords still stop immediately and other server
  refusals remain limited to six attempts (#15).
- Validate the Python executable and exact plugin script argument before
  reporting or stopping a PID. Recheck identity before subsequent signals;
  stale pidfiles cannot block startup or stop unrelated processes (#16).
- Start the MQTT test broker in its localhost-only default mode, avoiding
  Ubuntu AppArmor restrictions on temporary config files (#13). Treat a
  terminated zombie as stopped in the Docker wrapper regression test.

### Thanks
- @jurajs5 for requesting zone selection (#1).
- @derMeister21 and @jpunz for reporting the installation failure and finding
  the missing `packaging` workaround (#2).
- @cdanne, @Mathizze1981 and @mibahomethings for reporting and investigating
  the architecture failure (#3, #4).
- @stefan01220 (Stefan Regenfelder) for the investigated fixes and tests in
  #6 through #16, additional ARM64/Debian validation, and the 32-bit ARM
  investigation in #2.

## [1.0.2] - 2026-06-02

### Fixed
- `daemon/daemon`: derived plugin folder name from `$(basename "$0")` at
  runtime instead of hardcoding `"mammotion-mower"`. When LoxBerry assigns a
  uniqueness suffix (e.g. `mammotion-mower_ac3`) all constructed paths — bin,
  log, data, venv — now resolve correctly.
- `postinstall.sh`: detects the actual plugin folder by locating the installed
  `.py` file instead of assuming the folder name. The venv is now always
  created at the correct suffixed path so the daemon can find it.
- `webfrontend/htmlauth/index.cgi`: daemon path now uses `$lbpplugindir`
  (provided by `LoxBerry::System`) instead of the hardcoded base name, so
  "Save and restart daemon" fires the correct daemon script regardless of
  suffix.

## [1.0.1] - 2026-05-31

### Changed
- Centralized credential redaction: every error path (login retries,
  exhausted transient retries, and the unrecoverable-auth callback) now scrubs
  the account password out of log lines and the retained MQTT `_last_error`
  topic via a single `redact_secret()` helper.
- Web UI derives the daemon path from `$lbhomedir` instead of a hardcoded
  `/opt/loxberry/...` install root.

### Removed
- Dead `command_settle_seconds` config key (was declared and persisted but
  never read) and the unused `redact_url()` helper.

### Fixed
- Hoisted `import math` out of the per-cycle `extract_datapoints()` hot path.
- Added a debug log when the maintenance block is present but the blade-life
  counters resolve to `None`, to flag possible PyMammotion shape drift.

### Added
- `.github/workflows/validate.yml` CI gate (Python byte-compile, `bash -n`,
  JSON validity, `plugin.cfg` sanity, ruff) and a unit test for
  `extract_datapoints()` and `safe_segment()`.

## [1.0.0] - 2026-05-29

### Changed
- Plugin author set to `jovd83` in `plugin.cfg`; first stable release.

## [0.1.2] - 2026-05-28

### Fixed
- Resolved the misleading *"Account or password mismatch"* error that occurred
  even with valid credentials: Mammotion's server rejects any `App-Version`
  header that does not look like an official Mammotion-HA build. Added a
  configurable **App-Version fingerprint** (default `0.5.47`, sent as
  `App-Version: HA,2.<value>`). See PyMammotion #137 / Mammotion-HA #750.

## [0.1.1] - 2026-05-27

### Fixed
- Daemon now cleans its own pidfile on every exit path via `atexit`, so a
  self-terminating daemon no longer shows *"stopped (stale pidfile)"* forever.
- Permanent authentication failures (bad credentials, locked account, captcha)
  are detected and stop the daemon immediately instead of retrying, preventing
  Mammotion's anti-bruteforce lockout from being repeatedly re-triggered.

## [0.1.0] - 2026-05-22

### Added
- Initial release: bridges Mammotion robot mowers to the LoxBerry MQTT broker
  via PyMammotion, with live state streaming, per-device datapoint publishing,
  and an MQTT command bridge (start/pause/resume/cancel/dock/etc.).
- Zero-config MQTT broker auto-discovery from LoxBerry `general.json` plus
  automatic MQTT Gateway subscription registration (`mqtt_subscriptions.cfg`).
- `postinstall.sh` bootstraps a relocatable standalone CPython 3.13 venv when
  the system Python is older than 3.12 (required by PyMammotion).
- Plugin icons and a settings web UI with a live daemon-status pill and a
  *Last failure* banner sourced from the daemon log.
