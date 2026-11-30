#!/usr/bin/env bash
# COSMIC Wave Dock installer (Pop!_OS 24.04 LTS / COSMIC, Wayland).
# Idempotent: safe to run multiple times.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN_PY="${REPO_DIR}/src/main.py"

# gtk4-layer-shell is NOT packaged in Ubuntu 24.04 repositories: it is built
# from source below, so only its build dependencies come from apt.
APT_PACKAGES=(
    python3-gi
    python3-gi-cairo
    gir1.2-gtk-4.0
    git
    meson
    ninja-build
    libgtk-4-dev
    libwayland-dev
    wayland-protocols
    gobject-introspection
    libgirepository1.0-dev
)

LAYER_SHELL_REPO="https://github.com/wmww/gtk4-layer-shell.git"
LAYER_SHELL_SRC="/tmp/gtk4-layer-shell"

info() { printf '\033[1;34m[info]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[erro]\033[0m %s\n' "$*" >&2; exit 1; }

# --- Checks -----------------------------------------------------------------
command -v python3 >/dev/null 2>&1 || die "python3 not found."
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
    die "Python 3.12+ required (found: $(python3 --version 2>&1))."
fi

if [[ "${XDG_SESSION_TYPE:-}" != "wayland" ]]; then
    warn "XDG_SESSION_TYPE='${XDG_SESSION_TYPE:-unset}' (not wayland). The dock requires a Wayland session with layer-shell support."
fi

# --- System dependencies ----------------------------------------------------
info "Installing system dependencies (sudo required)..."
sudo apt update
sudo apt install -y "${APT_PACKAGES[@]}"

# --- Build gtk4-layer-shell from source ----------------------------------------
info "Building gtk4-layer-shell from source..."
rm -rf "${LAYER_SHELL_SRC}"
git clone "${LAYER_SHELL_REPO}" "${LAYER_SHELL_SRC}"
(
    cd "${LAYER_SHELL_SRC}"
    meson setup build -Dexamples=false -Ddocs=false -Dtests=false -Dvapi=false
    ninja -C build
    sudo ninja -C build install
)
sudo ldconfig

# /usr/local typelibs are not always on the default GI search path.
for dir in /usr/local/lib/*/girepository-1.0 /usr/local/lib/girepository-1.0 \
           /usr/local/lib64/girepository-1.0; do
    [[ -d "${dir}" ]] && export GI_TYPELIB_PATH="${dir}${GI_TYPELIB_PATH:+:${GI_TYPELIB_PATH}}"
done

# --- Verify bindings --------------------------------------------------------
info "Verifying GObject bindings..."
python3 - <<'PY'
import ctypes, ctypes.util, sys
import glob
local = sorted(glob.glob("/usr/local/lib*/libgtk4-layer-shell.so.0") + glob.glob("/usr/local/lib/*/libgtk4-layer-shell.so.0"))
for name in ("libgtk4-layer-shell.so.0", ctypes.util.find_library("gtk4-layer-shell"), *local):
    if not name:
        continue
    try:
        ctypes.CDLL(name, mode=ctypes.RTLD_GLOBAL)
        break
    except OSError:
        pass
else:
    sys.exit("libgtk4-layer-shell.so could not be loaded")
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gtk, Gtk4LayerShell  # noqa: F401
print("OK: Gtk 4 + Gtk4LayerShell available")
PY

chmod +x "${MAIN_PY}"

# --- Optional: launcher & autostart ------------------------------------------
ask() {
    [[ -t 0 ]] || return 1
    local reply
    read -r -p "$1 [y/N] " reply || return 1
    [[ "${reply}" =~ ^[YySs]$ ]]
}

write_desktop() {
    local target="$1" extra="$2"
    mkdir -p "$(dirname "${target}")"
    {
        printf '[Desktop Entry]\n'
        printf 'Type=Application\n'
        printf 'Name=COSMIC Wave Dock\n'
        printf 'Comment=Wayland dock with parabolic magnification\n'
        printf 'Exec=python3 "%s"\n' "${MAIN_PY}"
        printf 'Icon=user-desktop\n'
        printf 'Terminal=false\n'
        printf 'Categories=Utility;\n'
        printf '%s' "${extra}"
    } > "${target}"
    info "Created ${target}"
}

if ask "Create an application launcher entry?"; then
    write_desktop "${HOME}/.local/share/applications/cosmic-wave-dock.desktop" ""
fi
if ask "Start the dock automatically on login (autostart)?"; then
    write_desktop "${HOME}/.config/autostart/cosmic-wave-dock.desktop" $'X-GNOME-Autostart-enabled=true\n'
fi

info "Done. Run the dock with:  python3 \"${MAIN_PY}\""
