#!/usr/bin/env python3
"""COSMIC Wave Dock entry point.

IMPORTANT: libgtk4-layer-shell MUST be preloaded before importing Gtk
(see skills.md §1). Do not move the imports below the preload.
"""

import ctypes
import ctypes.util
import glob
import logging
import os
import sys


def _local_prefix_paths() -> tuple[list[str], list[str]]:
    """Locate libs/typelibs from a source build installed under /usr/local."""
    libs = sorted(glob.glob("/usr/local/lib*/libgtk4-layer-shell.so*")
                  + glob.glob("/usr/local/lib/*/libgtk4-layer-shell.so*"))
    typelib_dirs = [d for d in (
        *glob.glob("/usr/local/lib/*/girepository-1.0"),
        "/usr/local/lib/girepository-1.0",
        "/usr/local/lib64/girepository-1.0",
    ) if os.path.isdir(d)]
    return libs, typelib_dirs


def _preload_layer_shell() -> None:
    local_libs, typelib_dirs = _local_prefix_paths()

    # Must be set before `import gi` so /usr/local typelibs are discovered.
    if typelib_dirs:
        current = os.environ.get("GI_TYPELIB_PATH", "")
        missing = [d for d in typelib_dirs if d not in current.split(":")]
        if missing:
            os.environ["GI_TYPELIB_PATH"] = ":".join(missing + ([current] if current else []))

    candidates = [
        "libgtk4-layer-shell.so.0",
        "libgtk4-layer-shell.so",
        ctypes.util.find_library("gtk4-layer-shell"),
        "/usr/lib/x86_64-linux-gnu/libgtk4-layer-shell.so.0",
        "/usr/lib/aarch64-linux-gnu/libgtk4-layer-shell.so.0",
        *local_libs,
    ]
    for name in filter(None, candidates):
        try:
            ctypes.CDLL(name, mode=ctypes.RTLD_GLOBAL)
            return
        except OSError:
            continue
    sys.exit("libgtk4-layer-shell.so not found. Build it from source: run ./install.sh")


_preload_layer_shell()

import gi  # noqa: E402  (intentionally after the preload)

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402

from pathlib import Path  # noqa: E402

from config_manager import ConfigManager  # noqa: E402
from desktop_parser import scan_applications  # noqa: E402
from dock_widget import DockWindow  # noqa: E402

log = logging.getLogger("cosmic-wave-dock")

# Seeded on first run (only those actually installed are pinned).
DEFAULT_PINS = [
    "com.system76.CosmicFiles.desktop",
    "com.system76.CosmicTerm.desktop",
    "org.mozilla.firefox.desktop",
    "firefox.desktop",
    "com.system76.CosmicEdit.desktop",
    "com.system76.CosmicStore.desktop",
    "com.system76.CosmicSettings.desktop",
]


class DockApp(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id="dev.cosmicwavedock.Dock")
        self._window: DockWindow | None = None

    def do_activate(self) -> None:
        if self._window is not None:
            return
        if not LayerShell.is_supported():
            log.error("wlr-layer-shell is not supported by this compositor/session "
                      "(or the library was not preloaded). Refusing to run as a plain window.")
            self.quit()
            return

        provider = Gtk.CssProvider()
        provider.load_from_path(str(Path(__file__).resolve().parent / "style.css"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        config = ConfigManager()
        config.load()
        if config.created:
            installed = scan_applications()
            pins = [d for d in DEFAULT_PINS if d in installed]
            # keep only one Firefox variant
            if "org.mozilla.firefox.desktop" in pins and "firefox.desktop" in pins:
                pins.remove("firefox.desktop")
            config.update(pinned_apps=pins)
            config.save()

        self._window = DockWindow(self, config)
        self._window.present()


def main() -> int:
    level = os.environ.get("COSMIC_WAVE_DOCK_LOG", "INFO").upper()
    logging.basicConfig(level=getattr(logging, level, logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return DockApp().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
