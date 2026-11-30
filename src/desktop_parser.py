"""`.desktop` file discovery, tolerant parsing and safe `Exec=` sanitization.

Pure Python (no GTK imports) so it can be unit-tested in isolation.
"""

from __future__ import annotations

import logging
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SYSTEM_APPS_DIR = Path("/usr/share/applications")
USER_APPS_DIR = Path.home() / ".local/share/applications"

_FIELD_CODE = re.compile(r"%[fFuUdDnNickvm]")


@dataclass(frozen=True)
class DesktopEntry:
    desktop_id: str
    name: str
    icon: str
    exec_line: str
    terminal: bool
    path: Path


def sanitize_exec(exec_line: str, name: str = "", icon: str = "") -> list[str]:
    """Convert an `Exec=` value into a safe argv list (never use a shell)."""
    if not exec_line:
        return []
    try:
        tokens = shlex.split(exec_line, posix=True)
    except ValueError:
        return []  # unbalanced quotes -> invalid entry

    argv: list[str] = []
    for tok in tokens:
        if tok == "%i":
            if icon:
                argv += ["--icon", icon]
            continue
        if tok == "%c":
            if name:
                argv.append(name)
            continue
        tok = tok.replace("%%", "\0")      # protect literal '%%'
        tok = _FIELD_CODE.sub("", tok)     # strip %u %U %f %F ...
        tok = tok.replace("\0", "%")
        if tok:
            argv.append(tok)
    return argv


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() == "true"


def parse_desktop_file(path: Path, desktop_id: str) -> DesktopEntry | None:
    """Parse one `.desktop` file; return None if invalid or hidden."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        log.debug("Cannot read %s: %s", path, exc)
        return None

    fields: dict[str, str] = {}
    in_entry = False
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            if in_entry:
                break  # only the [Desktop Entry] group matters
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if "[" in key:  # localized keys, e.g. Name[pt_BR]
            continue
        fields.setdefault(key, value.strip())

    if fields.get("Type") != "Application":
        return None
    if _truthy(fields.get("NoDisplay")) or _truthy(fields.get("Hidden")):
        return None
    name, exec_line = fields.get("Name", ""), fields.get("Exec", "")
    if not name or not exec_line:
        return None

    return DesktopEntry(
        desktop_id=desktop_id,
        name=name,
        icon=fields.get("Icon", ""),
        exec_line=exec_line,
        terminal=_truthy(fields.get("Terminal")),
        path=path,
    )


def scan_applications() -> dict[str, DesktopEntry]:
    """Scan system then user dirs; user entries override by desktop id."""
    found: dict[str, DesktopEntry] = {}
    hidden_ids: set[str] = set()
    for base in (SYSTEM_APPS_DIR, USER_APPS_DIR):
        if not base.is_dir():
            continue
        try:
            files = sorted(base.rglob("*.desktop"))
        except OSError as exc:
            log.warning("Cannot scan %s: %s", base, exc)
            continue
        for path in files:
            desktop_id = str(path.relative_to(base)).replace("/", "-")
            try:
                entry = parse_desktop_file(path, desktop_id)
            except Exception:  # a bad file must never crash the dock
                log.exception("Unexpected error parsing %s", path)
                entry = None
            if entry:
                found[desktop_id] = entry
                hidden_ids.discard(desktop_id)
            else:
                found.pop(desktop_id, None)  # user NoDisplay hides system entry
    return found
