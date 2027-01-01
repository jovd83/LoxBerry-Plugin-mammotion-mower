#!/bin/bash
# postupgrade.sh — runs after postinstall.sh when the plugin was updated.
#
# Puts back the settings saved by preupgrade.sh and starts the new daemon.
# Arguments: see preupgrade.sh

CONFIGDIR="$5/config/plugins/$3"
BACKUP="/tmp/$1_upgrade"
DAEMON="$5/system/daemons/plugins/$2"

if [ ! -d "$BACKUP/config" ]; then
    echo "[postupgrade] no saved settings found"
    exit 0
fi

# Settings that are new in this version keep their default value.
if [ -f "$BACKUP/config/default.json" ] && ! python3 - "$CONFIGDIR/default.json" "$BACKUP/config/default.json" <<'PY'
import json
import sys

new, old = sys.argv[1:]
with open(new, encoding="utf-8-sig") as fh:
    cfg = json.load(fh)
with open(old, encoding="utf-8-sig") as fh:
    cfg.update(json.load(fh))
with open(old, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, indent=2, ensure_ascii=False)
PY
then
    echo "[postupgrade] WARNING: could not add new settings, restoring the old file as it is" >&2
fi

if ! cp -a "$BACKUP/config/." "$CONFIGDIR/"; then
    echo "[postupgrade] ERROR: could not restore the settings, they are still in $BACKUP" >&2
    exit 1
fi
rm -rf "$BACKUP"
chmod 0600 "$CONFIGDIR/default.json"
echo "[postupgrade] settings restored"

# The daemon ends by itself if the plugin is disabled, no need to try then.
if [ -x "$DAEMON" ] && python3 -c 'import json, sys; sys.exit(not json.load(open(sys.argv[1], encoding="utf-8-sig")).get("enabled"))' "$CONFIGDIR/default.json" 2>/dev/null; then
    "$DAEMON" start || echo "[postupgrade] WARNING: the daemon did not start, see the plugin log" >&2
fi

exit 0
