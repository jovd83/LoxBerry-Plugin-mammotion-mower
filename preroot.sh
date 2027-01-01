#!/bin/bash
# pip repair commands are often run as root. The installer later purges data
# as loxberry; restore ownership first so an upgrade can rebuild the venv.
set -eu
DATADIR="$5/data/plugins/$3"
if [ -d "$DATADIR" ]; then
    chown -R loxberry:loxberry "$DATADIR"
fi
