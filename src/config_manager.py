"""Persistent JSON configuration for COSMIC Wave Dock.

No GTK imports here: this module is pure Python and safe to import anywhere.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

CONFIG_VERSION = 1

DEFAULTS: dict[str, Any] = {
    "version": CONFIG_VERSION,
    "pinned_apps": [],
    "base_size": 44,
    "max_size": 72,
    "radius": 140,
    "bottom_margin": 8,
    "opacity": 0.55,
}

# key -> (min, max, type)
LIMITS: dict[str, tuple[float, float, type]] = {
    "base_size": (24, 128, int),
    "max_size": (24, 192, int),
    "radius": (40, 400, int),
    "bottom_margin": (0, 64, int),
    "opacity": (0.1, 1.0, float),
}


def default_config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "cosmic-wave-dock" / "config.json"


class ConfigManager:
    """Loads, validates and atomically saves the dock configuration."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_config_path()
        self.data: dict[str, Any] = self._validate({})
        self.created = False  # True when no config existed on load()

    # -- persistence ---------------------------------------------------------
    def load(self) -> None:
        if not self.path.exists():
            self.created = True
            self.data = self._validate({})
            self.save()
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("top-level JSON value must be an object")
        except (OSError, ValueError) as exc:
            log.warning("Invalid config (%s); backing up and using defaults.", exc)
            self._backup()
            self.data = self._validate({})
            self.save()
            return
        self.data = self._validate(raw)

    def save(self) -> None:
        """Atomic write: temp file in the same directory + os.replace."""
        tmp_name = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=self.path.parent,
                prefix=".config-", suffix=".tmp", delete=False,
            ) as tmp:
                tmp_name = tmp.name
                json.dump(self.data, tmp, indent=2, ensure_ascii=False)
                tmp.write("\n")
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_name, self.path)
        except OSError as exc:
            log.error("Could not save config: %s", exc)
            if tmp_name:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    def _backup(self) -> None:
        try:
            os.replace(self.path, self.path.with_name(self.path.name + ".bak"))
        except OSError as exc:
            log.error("Could not back up corrupt config: %s", exc)

    # -- access --------------------------------------------------------------
    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def update(self, **values: Any) -> None:
        """Update values, re-validate (clamp) and keep the result."""
        merged = dict(self.data)
        merged.update(values)
        self.data = self._validate(merged)

    def pin(self, desktop_id: str) -> None:
        if desktop_id not in self.data["pinned_apps"]:
            self.update(pinned_apps=[*self.data["pinned_apps"], desktop_id])

    def unpin(self, desktop_id: str) -> None:
        self.update(pinned_apps=[p for p in self.data["pinned_apps"] if p != desktop_id])

    # -- validation ----------------------------------------------------------
    @staticmethod
    def _validate(raw: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = dict(DEFAULTS)
        for key, (lo, hi, typ) in LIMITS.items():
            try:
                value = typ(raw.get(key, DEFAULTS[key]))
            except (TypeError, ValueError):
                value = DEFAULTS[key]
            if value != value:  # NaN
                value = DEFAULTS[key]
            out[key] = typ(min(max(value, lo), hi))
        if out["max_size"] < out["base_size"]:
            out["max_size"] = out["base_size"]

        pinned = raw.get("pinned_apps", DEFAULTS["pinned_apps"])
        seen: list[str] = []
        if isinstance(pinned, list):
            for item in pinned:
                if isinstance(item, str) and item and item not in seen:
                    seen.append(item)
        out["pinned_apps"] = seen
        out["version"] = CONFIG_VERSION
        return out
