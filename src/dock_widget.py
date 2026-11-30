"""Dock window: layer-shell setup, icons, wave magnification, menus.

Must be imported only AFTER main.py has preloaded libgtk4-layer-shell.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402

from config_manager import ConfigManager  # noqa: E402
from desktop_parser import DesktopEntry, sanitize_exec, scan_applications  # noqa: E402

log = logging.getLogger(__name__)

PAD_V = 10        # vertical padding inside the pill (each side)
PAD_H = 14        # horizontal padding inside the pill (each side)
SPACING = 8       # gap between icons in the base layout
LAUNCH_FEEDBACK_MS = 2500
SMOOTH_SPEED = 18.0
EPSILON = 0.1


# --------------------------------------------------------------------------
# Math (see skills.md §2)
# --------------------------------------------------------------------------
def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def target_size(mx: float, cx: float, base: float, max_size: float, radius: float) -> float:
    """Cosine falloff: `max_size` at the pointer, `base` at/after `radius`."""
    t = clamp(1.0 - abs(mx - cx) / radius, 0.0, 1.0)
    w = (1.0 + math.cos(math.pi * (1.0 - t))) / 2.0
    return base + (max_size - base) * w


def smooth_factor(dt: float, speed: float = SMOOTH_SPEED) -> float:
    """Frame-rate independent lerp factor (exponential decay)."""
    return 1.0 - math.exp(-speed * dt)


# --------------------------------------------------------------------------
@dataclass
class DockItem:
    entry: DesktopEntry
    image: Gtk.Image
    center: float          # x center in the BASE (unscaled) layout
    size: float            # current animated size
    shown_px: int = 0      # last pixel size applied to the widget


def _set_icon(image: Gtk.Image, icon: str) -> None:
    theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    if icon and icon.startswith("/") and Path(icon).is_file():
        image.set_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(icon)))
    elif icon and theme.has_icon(icon):
        image.set_from_icon_name(icon)
    else:
        image.set_from_icon_name("application-x-executable")


class DockWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, config: ConfigManager) -> None:
        super().__init__(application=app)
        self.config = config
        self.catalog: dict[str, DesktopEntry] = scan_applications()
        self.items: list[DockItem] = []
        self._widgets: list[Gtk.Widget] = []
        self._hover = False
        self._mouse_x = 0.0
        self._tick_id = 0
        self._last_frame_time: int | None = None
        self._popover: Gtk.PopoverMenu | None = None
        self._settings: Gtk.Window | None = None
        self._picker: Gtk.Window | None = None
        self._win_h = 0
        self._win_pad = 0
        self._pill_rect = (0, 0, 0, 0)

        self.set_title("COSMIC Wave Dock")
        self.set_decorated(False)
        self.set_resizable(False)
        self.add_css_class("dock-window")

        # Layer shell: bottom edge, TOP layer, fixed exclusive zone.
        LayerShell.init_for_window(self)
        LayerShell.set_namespace(self, "cosmic-wave-dock")
        LayerShell.set_layer(self, LayerShell.Layer.TOP)
        LayerShell.set_anchor(self, LayerShell.Edge.BOTTOM, True)
        LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.NONE)

        self._fixed = Gtk.Fixed()
        self.set_child(self._fixed)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._on_motion)
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self._fixed.add_controller(motion)

        right = Gtk.GestureClick()
        right.set_button(3)
        right.connect("pressed", self._on_background_right_click)
        self._fixed.add_controller(right)

        self._install_actions()

        self._opacity_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self._opacity_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1,
        )
        self._apply_opacity()
        self.rebuild()

    # -- configuration -------------------------------------------------------
    def update_config(self, **values) -> None:
        self.config.update(**values)
        self.config.save()
        if set(values) == {"opacity"}:
            self._apply_opacity()
        else:
            self._apply_opacity()
            self.rebuild()

    def _apply_opacity(self) -> None:
        css = f".dock-pill {{ background-color: rgba(30, 30, 36, {self.config['opacity']:.2f}); }}"
        try:
            self._opacity_provider.load_from_string(css)
        except AttributeError:  # GTK < 4.12
            self._opacity_provider.load_from_data(css.encode())

    # -- layout --------------------------------------------------------------
    def rebuild(self) -> None:
        cfg = self.config
        base, mx = cfg["base_size"], cfg["max_size"]
        margin = cfg["bottom_margin"]

        for w in self._widgets:
            self._fixed.remove(w)
        self._widgets.clear()
        self.items.clear()

        entries = [self.catalog[i] for i in cfg["pinned_apps"] if i in self.catalog]
        slots = max(len(entries), 1)
        layout_w = slots * base + (slots - 1) * SPACING
        pill_w = layout_w + 2 * PAD_H
        pill_h = base + 2 * PAD_V
        extra = mx - base
        self._win_pad = extra // 2
        win_w = pill_w + 2 * self._win_pad
        self._win_h = pill_h + extra

        self._fixed.set_size_request(win_w, self._win_h)
        self.set_default_size(win_w, self._win_h)

        pill = Gtk.Box()
        pill.add_css_class("dock-pill")
        pill.set_size_request(pill_w, pill_h)
        self._fixed.put(pill, self._win_pad, self._win_h - pill_h)
        self._widgets.append(pill)
        self._pill_rect = (self._win_pad, self._win_h - pill_h, pill_w, pill_h)

        for i, entry in enumerate(entries):
            image = Gtk.Image()
            _set_icon(image, entry.icon)
            image.add_css_class("dock-icon")
            image.set_halign(Gtk.Align.START)
            image.set_valign(Gtk.Align.START)
            image.set_tooltip_text(entry.name)

            left = Gtk.GestureClick()
            left.set_button(1)
            left.connect("released", self._on_icon_click, entry, image)
            image.add_controller(left)
            right = Gtk.GestureClick()
            right.set_button(3)
            right.connect("pressed", self._on_icon_right_click, entry, image)
            image.add_controller(right)

            center = self._win_pad + PAD_H + i * (base + SPACING) + base / 2
            self._fixed.put(image, 0, 0)
            self._widgets.append(image)
            self.items.append(DockItem(entry, image, center, float(base)))

        self._layout_items()

        # Fixed exclusive zone: base height + vertical padding + bottom margin.
        # (No auto_exclusive_zone: zoom overflow overlaps content instead of pushing it.)
        LayerShell.set_margin(self, LayerShell.Edge.BOTTOM, margin)
        LayerShell.set_exclusive_zone(self, base + 2 * PAD_V + margin)

    def _layout_items(self) -> None:
        for it in self.items:
            s = it.size
            self._fixed.move(it.image, it.center - s / 2, self._win_h - PAD_V - s)
            px = max(1, round(s))
            if px != it.shown_px:
                it.image.set_pixel_size(px)
                it.shown_px = px

    # -- hover / animation ---------------------------------------------------
    def _on_motion(self, _ctrl, x: float, _y: float) -> None:
        self._mouse_x = x
        self._hover = True
        self._ensure_tick()

    def _on_leave(self, _ctrl) -> None:
        self._hover = False
        self._ensure_tick()

    def _ensure_tick(self) -> None:
        if not self._tick_id and self.items:
            self._last_frame_time = None
            self._tick_id = self._fixed.add_tick_callback(self._on_tick)

    def _on_tick(self, _widget, frame_clock) -> bool:
        now = frame_clock.get_frame_time()
        dt = 1 / 60 if self._last_frame_time is None else (now - self._last_frame_time) / 1e6
        self._last_frame_time = now
        dt = clamp(dt, 0.0, 0.05)
        k = smooth_factor(dt)

        base, mx, radius = self.config["base_size"], self.config["max_size"], self.config["radius"]
        converged = True
        for it in self.items:
            # Distance always measured against the BASE layout center (no feedback loop).
            tgt = target_size(self._mouse_x, it.center, base, mx, radius) if self._hover else float(base)
            it.size = lerp(it.size, tgt, k)
            if abs(it.size - tgt) < EPSILON:
                it.size = tgt
            else:
                converged = False
        self._layout_items()

        if converged and not self._hover:
            self._tick_id = 0
            return GLib.SOURCE_REMOVE  # idle: no more callbacks, ~0% CPU
        return GLib.SOURCE_CONTINUE

    # -- launching -----------------------------------------------------------
    def _on_icon_click(self, _g, _n, _x, _y, entry: DesktopEntry, image: Gtk.Image) -> None:
        self.launch(entry, image)

    def launch(self, entry: DesktopEntry, image: Gtk.Image | None = None) -> None:
        if image is not None:
            image.remove_css_class("launch-error")
            image.add_css_class("launching")
            GLib.timeout_add(LAUNCH_FEEDBACK_MS, self._clear_launching, image)

        info = Gio.DesktopAppInfo.new(entry.desktop_id)
        if info is None:
            self._launch_fallback(entry, image)
            return
        info.launch_uris_async(None, None, None, self._on_launch_done, (entry, image))

    def _on_launch_done(self, source, result, data) -> None:
        entry, image = data
        try:
            source.launch_uris_finish(result)
        except GLib.Error as exc:
            log.warning("Gio launch failed for %s (%s); trying Exec fallback.", entry.desktop_id, exc.message)
            self._launch_fallback(entry, image)

    def _launch_fallback(self, entry: DesktopEntry, image: Gtk.Image | None) -> None:
        argv = sanitize_exec(entry.exec_line, entry.name, entry.icon)
        if not argv or entry.terminal:
            log.error("Cannot launch %s: invalid Exec or terminal app.", entry.desktop_id)
            self._mark_error(image)
            return
        try:
            Gio.Subprocess.new(argv, Gio.SubprocessFlags.NONE)
        except GLib.Error as exc:
            log.error("Failed to start %s: %s", argv, exc.message)
            self._mark_error(image)

    def _mark_error(self, image: Gtk.Image | None) -> None:
        if image is not None:
            image.remove_css_class("launching")
            image.add_css_class("launch-error")

    def _clear_launching(self, image: Gtk.Image) -> bool:
        image.remove_css_class("launching")
        return GLib.SOURCE_REMOVE

    # -- context menu --------------------------------------------------------
    def _install_actions(self) -> None:
        group = Gio.SimpleActionGroup()
        for name in ("open", "unpin", "pin"):
            action = Gio.SimpleAction.new(name, GLib.VariantType.new("s"))
            action.connect("activate", getattr(self, f"_act_{name}"))
            group.add_action(action)
        for name in ("add", "settings"):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", getattr(self, f"_act_{name}"))
            group.add_action(action)
        self.insert_action_group("dock", group)

    def _act_open(self, _a, param) -> None:
        entry = self.catalog.get(param.get_string())
        if entry:
            image = next((i.image for i in self.items if i.entry.desktop_id == entry.desktop_id), None)
            self.launch(entry, image)

    def _act_unpin(self, _a, param) -> None:
        self.config.unpin(param.get_string())
        self.config.save()
        self.rebuild()

    def _act_pin(self, _a, param) -> None:
        self.config.pin(param.get_string())
        self.config.save()
        self.rebuild()

    def _act_add(self, _a, _p) -> None:
        if self._picker:
            self._picker.present()
            return
        self.catalog = scan_applications()
        self._picker = AppPicker(self)
        self._picker.connect("close-request", self._on_picker_closed)
        self._picker.present()

    def _on_picker_closed(self, _w) -> bool:
        self._picker = None
        return False

    def _act_settings(self, _a, _p) -> None:
        if self._settings:
            self._settings.present()
            return
        self._settings = SettingsWindow(self)
        self._settings.connect("close-request", self._on_settings_closed)
        self._settings.present()

    def _on_settings_closed(self, _w) -> bool:
        self._settings = None
        return False

    @staticmethod
    def _targeted(label: str, action: str, target: str) -> Gio.MenuItem:
        item = Gio.MenuItem.new(label, None)
        item.set_action_and_target_value(action, GLib.Variant.new_string(target))
        return item

    def _show_menu(self, parent: Gtk.Widget, x: float, y: float, entry: DesktopEntry | None) -> None:
        menu = Gio.Menu()
        if entry:
            section = Gio.Menu()
            section.append_item(self._targeted("Open", "dock.open", entry.desktop_id))
            section.append_item(self._targeted("Remove from dock", "dock.unpin", entry.desktop_id))
            menu.append_section(None, section)
        section = Gio.Menu()
        section.append("Add app…", "dock.add")
        section.append("Settings…", "dock.settings")
        menu.append_section(None, section)

        if self._popover is not None:
            self._popover.popdown()
        popover = Gtk.PopoverMenu.new_from_model(menu)
        popover.set_parent(parent)
        popover.set_has_arrow(False)
        if entry is None:
            rect = Gdk.Rectangle()
            rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
            popover.set_pointing_to(rect)
        popover.connect("closed", lambda p: GLib.idle_add(self._dispose_popover, p))
        self._popover = popover
        popover.popup()

    def _dispose_popover(self, popover: Gtk.Popover) -> bool:
        popover.unparent()
        if self._popover is popover:
            self._popover = None
        return GLib.SOURCE_REMOVE

    def _on_icon_right_click(self, gesture, _n, x, y, entry: DesktopEntry, image: Gtk.Image) -> None:
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._show_menu(image, x, y, entry)

    def _on_background_right_click(self, _g, _n, x: float, y: float) -> None:
        px, py, pw, ph = self._pill_rect
        if px <= x <= px + pw and py <= y <= py + ph:
            self._show_menu(self._fixed, x, y, None)


# --------------------------------------------------------------------------
class AppPicker(Gtk.Window):
    """Searchable list of installed apps to pin to the dock."""

    def __init__(self, dock: DockWindow) -> None:
        super().__init__(title="Add app to dock")
        self.dock = dock
        self.set_default_size(380, 480)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(8)
        self.set_child(box)

        self._search = Gtk.SearchEntry()
        self._search.connect("search-changed", lambda _e: self._list.invalidate_filter())
        box.append(self._search)

        scroller = Gtk.ScrolledWindow(vexpand=True)
        self._list = Gtk.ListBox()
        self._list.set_filter_func(self._filter)
        self._list.connect("row-activated", self._on_row_activated)
        scroller.set_child(self._list)
        box.append(scroller)

        pinned = set(dock.config["pinned_apps"])
        entries = sorted(dock.catalog.values(), key=lambda e: e.name.casefold())
        for entry in entries:
            if entry.desktop_id in pinned:
                continue
            row = Gtk.ListBoxRow()
            row.desktop_id = entry.desktop_id
            row.search_text = entry.name.casefold()
            hbox = Gtk.Box(spacing=10)
            image = Gtk.Image()
            _set_icon(image, entry.icon)
            image.set_pixel_size(32)
            hbox.append(image)
            hbox.append(Gtk.Label(label=entry.name, xalign=0))
            row.set_child(hbox)
            self._list.append(row)

    def _filter(self, row: Gtk.ListBoxRow) -> bool:
        text = self._search.get_text().casefold()
        return text in getattr(row, "search_text", "")

    def _on_row_activated(self, _list, row: Gtk.ListBoxRow) -> None:
        self.dock.config.pin(row.desktop_id)
        self.dock.config.save()
        self.dock.rebuild()
        self.close()


class SettingsWindow(Gtk.Window):
    def __init__(self, dock: DockWindow) -> None:
        super().__init__(title="COSMIC Wave Dock — Settings")
        self.dock = dock
        self.set_resizable(False)

        grid = Gtk.Grid(row_spacing=10, column_spacing=16)
        for side in ("top", "bottom", "start", "end"):
            getattr(grid, f"set_margin_{side}")(16)
        self.set_child(grid)

        rows = [
            ("Base icon size (px)", "base_size", 24, 128, 1),
            ("Max icon size (px)", "max_size", 24, 192, 1),
            ("Zoom radius (px)", "radius", 40, 400, 5),
            ("Bottom margin (px)", "bottom_margin", 0, 64, 1),
        ]
        for r, (label, key, lo, hi, step) in enumerate(rows):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, r, 1, 1)
            spin = Gtk.SpinButton.new_with_range(lo, hi, step)
            spin.set_value(dock.config[key])
            spin.connect("value-changed", self._on_spin, key)
            grid.attach(spin, 1, r, 1, 1)

        r = len(rows)
        grid.attach(Gtk.Label(label="Opacity", xalign=0), 0, r, 1, 1)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.1, 1.0, 0.05)
        scale.set_value(dock.config["opacity"])
        scale.set_draw_value(True)
        scale.set_size_request(180, -1)
        scale.connect("value-changed", self._on_scale)
        grid.attach(scale, 1, r, 1, 1)

    def _on_spin(self, spin: Gtk.SpinButton, key: str) -> None:
        value = int(spin.get_value())
        if value != self.dock.config[key]:
            self.dock.update_config(**{key: value})

    def _on_scale(self, scale: Gtk.Scale) -> None:
        self.dock.update_config(opacity=round(scale.get_value(), 2))
