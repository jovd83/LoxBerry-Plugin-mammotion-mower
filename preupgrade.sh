#!/bin/bash
# preupgrade.sh — runs before plugininstall.pl deletes the old version.
#
# The installer removes config/plugins/<folder> on every update. Save the
# settings (Mammotion account, MQTT, ...) so that postupgrade.sh can put them
# back, and stop the daemon, which would otherwise go on with deleted files.
#
# Arguments: 1 = temp name of this installation, 2 = plugin name,
#            3 = plugin folder, 4 = version, 5 = LoxBerry base folder

CONFIGDIR="$5/config/plugins/$3"
BACKUP="/tmp/$1_upgrade"
DAEMON="$5/system/daemons/plugins/$2"

if [ ! -d "$CONFIGDIR" ]; then
    echo "[preupgrade] no settings to save"
    exit 0
fi

# The settings contain the password: nobody else may read the copy.
# Exit code 2 stops the update before anything is deleted.
umask 077
if ! mkdir "$BACKUP" || ! cp -a "$CONFIGDIR" "$BACKUP/config"; then
    echo "[preupgrade] ERROR: could not save the settings to $BACKUP, update stopped" >&2
    exit 2
fi
echo "[preupgrade] settings saved"

if [ -x "$DAEMON" ]; then
    "$DAEMON" stop || true
fi

exit 0
