#!/bin/bash
# postinstall.sh — runs once after plugininstall.pl extracts the plugin.
#
# Jobs:
#   1. Make sure the CGI is executable (LoxBerry's chmod step sometimes fails).
#   2. Provide a Python ≥ 3.13 interpreter. pymammotion uses Python 3.12+
#      f-string syntax (PEP 701) that does not parse on Python 3.11, which
#      is the version shipped by LoxBerry 3.x (Debian Bookworm). When the
#      system python is too old, download a relocatable Python 3.13 from
#      Astral's python-build-standalone — a ~30 MB tarball, no system deps.
#   3. Create a venv with that interpreter and pip-install pymammotion,
#      packaging and paho-mqtt into it. The daemon's wrapper picks up the
#      venv python automatically.

set -eu

BASENAME="mammotion-mower"
LBHOMEDIR="${5:-${LBHOMEDIR:-}}"
if [ -z "$LBHOMEDIR" ]; then
    echo "[postinstall] ERROR: LBHOMEDIR is not set" >&2
    exit 1
fi

# LoxBerry installs the bin file before running postinstall. Use it to find
# the actual plugin folder name, which may carry a suffix (_ac3, _b7f, …)
# when more than one instance of this plugin was ever installed.
_found_bin=$(find "$LBHOMEDIR/bin/plugins" -name "${BASENAME}.py" -maxdepth 2 2>/dev/null | head -1)
if [ -n "${3:-}" ]; then
    PLUGINDIR="$3"
elif [ -n "$_found_bin" ]; then
    PLUGINDIR="$(basename "$(dirname "$_found_bin")")"
else
    PLUGINDIR="$BASENAME"
fi

HTMLAUTHDIR="$LBHOMEDIR/webfrontend/htmlauth/plugins/$PLUGINDIR"
DATADIR="$LBHOMEDIR/data/plugins/$PLUGINDIR"
VENVDIR="$DATADIR/venv"
STANDALONE_DIR="$DATADIR/python-standalone"
HEADLESS_WHEEL="$LBHOMEDIR/bin/plugins/$PLUGINDIR/vendor/pymammotion-0.12.0+loxberry.1-py3-none-any.whl"
HEADLESS_SHA256="fe14cb0fedb67bcc62a7d0c36111a4d6ec51401c3058eea3dbefb00917960ac5"
if ! printf '%s  %s\n' "$HEADLESS_SHA256" "$HEADLESS_WHEEL" | sha256sum --check --status; then
    echo "[postinstall] ERROR: bundled headless client is missing or its SHA256 differs" >&2
    exit 1
fi

# python-build-standalone release pin — bump as needed.
PBS_TAG="20260510"
PBS_VERSION="3.13.13"

ME="$(id -un)"
echo "[postinstall] running as user: $ME"

run_as_loxberry() {
    # Run a command as the loxberry user. If we're already loxberry, fork
    # directly (su requires PAM and may fail in containerized contexts).
    if [ "$ME" = "loxberry" ]; then
        bash -c "$1"
    else
        su loxberry -s /bin/bash -c "$1"
    fi
}

# -------------------------------------------------------------- CGI ---
echo "[postinstall] fixing CGI permissions"
if [ -f "$HTMLAUTHDIR/index.cgi" ]; then
    chmod 0755 "$HTMLAUTHDIR/index.cgi" 2>&1 || true
    chown loxberry:loxberry "$HTMLAUTHDIR/index.cgi" 2>&1 || true
fi

# --------------------------------------------------------- data dir ---
echo "[postinstall] preparing data directory"
mkdir -p "$DATADIR" 2>&1 || true
chown -R loxberry:loxberry "$DATADIR" 2>&1 || true

# ------------------------------------------------- python interpreter ---
# Pick the best available Python: system if >= 3.12, otherwise standalone.
SYSTEM_PYTHON="/usr/bin/python3"
PYTHON_BIN=""

if [ -x "$SYSTEM_PYTHON" ]; then
    SYS_VER="$("$SYSTEM_PYTHON" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")' 2>/dev/null || echo "0.0")"
    SYS_MAJOR="${SYS_VER%.*}"
    SYS_MINOR="${SYS_VER#*.}"
    echo "[postinstall] system python: $SYSTEM_PYTHON ($SYS_VER)"
    if [ "$SYS_MAJOR" = "3" ] && [ "$SYS_MINOR" -ge 13 ]; then
        PYTHON_BIN="$SYSTEM_PYTHON"
    fi
fi

if [ -z "$PYTHON_BIN" ]; then
    echo "[postinstall] system python is too old for pymammotion (needs 3.13+)"

    # Pick the right arch for python-build-standalone.
    ARCH="$(uname -m)"
    case "$ARCH" in
        x86_64)  PBS_ARCH="x86_64-unknown-linux-gnu" ;;
        aarch64) PBS_ARCH="aarch64-unknown-linux-gnu" ;;
        armv7l|armhf)
            echo "[postinstall] ERROR: 32-bit ARM (armv7l) is not supported by python-build-standalone." >&2
            echo "[postinstall] Please run this plugin on a 64-bit LoxBerry (RPi 4/5 with arm64 OS, or x86_64)." >&2
            exit 1
            ;;
        *)
            echo "[postinstall] ERROR: unsupported architecture: $ARCH" >&2
            exit 1
            ;;
    esac

    PBS_TARBALL="cpython-${PBS_VERSION}+${PBS_TAG}-${PBS_ARCH}-install_only_stripped.tar.gz"
    PBS_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/${PBS_TARBALL}"

    if [ ! -x "$STANDALONE_DIR/python/bin/python3" ]; then
        echo "[postinstall] downloading $PBS_TARBALL (~30 MB, one time)"
        rm -rf "$STANDALONE_DIR"
        mkdir -p "$STANDALONE_DIR"
        chown -R loxberry:loxberry "$STANDALONE_DIR" 2>&1 || true
        if ! run_as_loxberry "curl -fsSL --retry 3 --max-time 600 -o '$STANDALONE_DIR/python.tar.gz' '$PBS_URL'"; then
            echo "[postinstall] ERROR: download failed — check internet access" >&2
            exit 1
        fi
        echo "[postinstall] extracting tarball"
        run_as_loxberry "tar xzf '$STANDALONE_DIR/python.tar.gz' -C '$STANDALONE_DIR'"
        rm -f "$STANDALONE_DIR/python.tar.gz"
    fi

    if [ -x "$STANDALONE_DIR/python/bin/python3" ]; then
        PYTHON_BIN="$STANDALONE_DIR/python/bin/python3"
        echo "[postinstall] using standalone python: $PYTHON_BIN ($("$PYTHON_BIN" --version 2>&1))"
    else
        echo "[postinstall] ERROR: standalone python not executable after extract" >&2
        exit 1
    fi
fi

# --------------------------------------------------------------- venv ---
# A previous release may have created its venv with Python 3.11 or 3.12.
if [ -x "$VENVDIR/bin/python3" ] && ! "$VENVDIR/bin/python3" -c 'import sys; sys.exit(sys.version_info < (3, 13))'; then
    echo "[postinstall] replacing venv with an unsupported Python version"
    rm -rf "$VENVDIR"
fi
if [ -f "$VENVDIR/pyvenv.cfg" ] && grep -q '^include-system-site-packages = true' "$VENVDIR/pyvenv.cfg"; then
    echo "[postinstall] replacing venv that inherits system packages"
    rm -rf "$VENVDIR"
fi
# Drop any stale incomplete venv from a previous failed install.
if [ -d "$VENVDIR" ] && [ ! -x "$VENVDIR/bin/python3" ]; then
    echo "[postinstall] removing stale incomplete venv at $VENVDIR"
    rm -rf "$VENVDIR" 2>&1 || true
fi

if [ ! -x "$VENVDIR/bin/python3" ]; then
    echo "[postinstall] creating venv at $VENVDIR (interpreter: $PYTHON_BIN)"
    # Keep system orjson/Pillow packages outside this plugin's environment.
    if run_as_loxberry "'$PYTHON_BIN' -m venv '$VENVDIR' 2>&1"; then
        echo "[postinstall] venv created"
    else
        echo "[postinstall] ERROR: venv creation failed" >&2
        exit 1
    fi
fi

# ---------------------------------------------------------- pymammotion ---
if [ -x "$VENVDIR/bin/pip" ]; then
    echo "[postinstall] installing pymammotion into the venv (this may take 1-3 min)"
    run_as_loxberry "'$VENVDIR/bin/pip' install --quiet --upgrade pip" || true
    # pymammotion imports "packaging" but does not declare it as a dependency.
    if run_as_loxberry "'$VENVDIR/bin/pip' install --quiet --upgrade '$HEADLESS_WHEEL' packaging 'paho-mqtt>=1.6,<3'"; then
        echo "[postinstall] pymammotion installed in venv"
        # pip does not remove dependencies that a previous version needed.
        run_as_loxberry "'$VENVDIR/bin/python3' -m pip uninstall --quiet -y webrtc-models orjson pillow"
        run_as_loxberry "'$VENVDIR/bin/python3' -m pip check"
        # Confirm it actually imports — catches Python-version mismatches early.
        if run_as_loxberry "'$VENVDIR/bin/python3' -c 'from pymammotion.client import MammotionClient; import paho.mqtt.client; import importlib.metadata as m; import importlib.util as u; assert m.version(\"pymammotion\") == \"0.12.0+loxberry.1\"; assert u.find_spec(\"orjson\") is None; assert u.find_spec(\"PIL\") is None; print(\"[postinstall] headless MammotionClient import OK; no orjson/Pillow\")'"; then
            :
        else
            echo "[postinstall] ERROR: MammotionClient import failed" >&2
            exit 1
        fi
    else
        echo "[postinstall] WARNING: pip install pymammotion failed." >&2
        echo "[postinstall] You can install it manually with:" >&2
        echo "[postinstall]   su loxberry -c '$VENVDIR/bin/pip install $HEADLESS_WHEEL packaging paho-mqtt'" >&2
        exit 1
    fi
else
    echo "[postinstall] ERROR: venv pip not available — abort" >&2
    exit 1
fi

echo "[postinstall] done"
exit 0
