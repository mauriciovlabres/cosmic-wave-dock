# 🌊 COSMIC Wave Dock

A lightweight, native **Wayland** dock with a smooth macOS-style **parabolic magnification (wave) effect**, built for **Pop!_OS 24.04 LTS (COSMIC Desktop)**.

![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![GTK](https://img.shields.io/badge/GTK-4-green)
![Wayland](https://img.shields.io/badge/Wayland-layer--shell-orange)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

<!-- TODO: replace with a real demo -->
> 📸 **Demo placeholder** — add a GIF/screenshot here:
>
> `![COSMIC Wave Dock demo](docs/demo.gif)`

## The problem

Popular Linux docks such as **Plank** were designed around X11: they rely on EWMH hints, absolute window positioning and libraries like `libwnck`. On **COSMIC / Wayland** these assumptions break — clients cannot position themselves, reserve screen space or inspect other windows the way X11 allowed. The result: docks that don't anchor, render in the wrong place, or don't start at all.

## The solution

COSMIC Wave Dock uses the **`wlr-layer-shell`** protocol through **`gtk4-layer-shell`**, which is the sanctioned Wayland way to build panels and docks:

- Anchored to the **bottom edge**, on the **TOP layer**, centered, with a floating translucent look (pure GTK4 CSS).
- **Zero X11 dependencies** — no `python-xlib`, `wnck`, `xdotool`, Qt or Tk.
- **~0% CPU at idle**: the 60 fps animation tick runs only while hovering or settling.
- Smooth cosine/parabolic wave: **44 px → 72 px** within a **140 px** radius, with frame-rate independent interpolation.
- Reads `.desktop` files, safely sanitizes `Exec=` lines, launches apps asynchronously with visual feedback, and offers a right-click context menu (pin/unpin apps, settings).

## Specification-Driven AI Development

This project is built with a **specification-first workflow**: the architecture is fixed *before* any application code is written, and AI coding agents implement against it.

| File | Purpose |
|---|---|
| [`agent.md`](agent.md) | Full MVP v1.0 spec: goals, mandatory stack, architectural constraints, functional requirements, directory layout and QA gate. |
| [`skills.md`](skills.md) | Technical guardrails: `libgtk4-layer-shell` preload via `ctypes`, magnification math, safe `Exec=` sanitization, exact `apt` dependencies. |

Workflow: **spec → human review → AI implementation → QA gate validation**. This keeps AI-generated code deterministic, reviewable and aligned with hard platform constraints (e.g. the layer-shell preload that silently fails if done wrong).

## Requirements

- Pop!_OS 24.04 LTS (COSMIC, Wayland session)
- Python 3.12+
- System packages and a from-source build of [`gtk4-layer-shell`](https://github.com/wmww/gtk4-layer-shell) (not packaged in Ubuntu 24.04); `install.sh` handles both (requires `sudo`)

## Installation

```bash
git clone https://github.com/<your-user>/cosmic-wave-dock.git
cd cosmic-wave-dock
./install.sh
python3 src/main.py
```

## Configuration

Stored at `~/.config/cosmic-wave-dock/config.json` (created on first run, editable via the right-click menu):

```json
{
  "version": 1,
  "pinned_apps": ["org.mozilla.firefox.desktop", "org.gnome.Nautilus.desktop"],
  "base_size": 44,
  "max_size": 72,
  "radius": 140,
  "bottom_margin": 8,
  "opacity": 0.55
}
```

## Project structure

```
├── agent.md · skills.md · README.md
├── install.sh · requirements.txt
└── src/
    ├── main.py            # bootstrap + layer-shell preload
    ├── dock_widget.py     # window, icons, wave animation, menus
    ├── desktop_parser.py  # .desktop parsing + Exec sanitization
    ├── config_manager.py  # persistent JSON config
    └── style.css          # translucent floating style
```

## QA / Validation checklist

- [ ] `./install.sh` succeeds on a clean Pop!_OS 24.04
- [ ] Dock anchored at the bottom, centered, TOP layer, no window decorations
- [ ] No layer-shell fallback warning in the logs
- [ ] No X11 dependency (`grep -rE "Xlib|wnck|xdotool|PyQt|tkinter" src/` is empty)
- [ ] Smooth wave magnification 44 → 72 px, 140 px radius
- [ ] ~0% CPU at idle
- [ ] Apps launch asynchronously with visual feedback
- [ ] `Exec=` with `%u`, `%F`, `%%`, quotes handled correctly
- [ ] Right-click pin/unpin and settings persist across restarts
- [ ] Missing/corrupt `config.json` doesn't crash the dock

## Roadmap

Running-app indicators, auto-hide, drag-and-drop reordering, multi-monitor support, theming.

## License

Released under the [MIT License](LICENSE).
