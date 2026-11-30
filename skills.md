# skills.md — Guardrails técnicos obrigatórios

Estes padrões são **mandatórios** na implementação. Complementam o `agent.md`.

## 1. Pré-carregamento de `libgtk4-layer-shell.so` (ANTES de `Gtk`)

No Ubuntu/Pop!_OS 24.04, se `libgtk4-layer-shell` não for carregada antes de `libwayland-client`/GTK, o layer-shell falha silenciosamente e a janela vira uma janela comum flutuante. O `ctypes.CDLL` com `RTLD_GLOBAL` deve ocorrer **antes** de qualquer `from gi.repository import Gtk`.

```python
# src/main.py — as primeiras linhas executáveis do programa
import ctypes
import ctypes.util
import sys

def _preload_layer_shell() -> None:
    candidates = [
        "libgtk4-layer-shell.so.0",
        "libgtk4-layer-shell.so",
        ctypes.util.find_library("gtk4-layer-shell"),
        "/usr/lib/x86_64-linux-gnu/libgtk4-layer-shell.so.0",
        "/usr/lib/aarch64-linux-gnu/libgtk4-layer-shell.so.0",
    ]
    for name in filter(None, candidates):
        try:
            ctypes.CDLL(name, mode=ctypes.RTLD_GLOBAL)
            return
        except OSError:
            continue
    sys.exit("libgtk4-layer-shell.so não encontrada. Compile-a: ./install.sh (ver §4)")

_preload_layer_shell()

import gi  # noqa: E402  (intencionalmente após o preload)
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gtk, Gtk4LayerShell  # noqa: E402
```

Regras:
- Nenhum outro módulo (`dock_widget.py`, etc.) pode importar `Gtk` antes de `main.py` executar o preload; `main.py` importa os módulos internos **depois**.
- Validar em runtime: `Gtk4LayerShell.is_supported()`; se `False`, encerrar com mensagem clara (nunca degradar silenciosamente).
- Configuração: `init_for_window(win)`, `set_layer(win, Layer.TOP)`, `set_anchor(win, Edge.BOTTOM, True)`, `set_margin(win, Edge.BOTTOM, margin)`, `set_namespace(win, "cosmic-wave-dock")`, `set_keyboard_mode(win, KeyboardMode.NONE)`.

## 2. Curva de ampliação (cosseno/parábola) com `lerp`

Para cada ícone `i` com centro `cx_i` e cursor em `mx`:

```
d      = |mx − cx_i|
t      = clamp(1 − d / R, 0, 1)            # R = radius (140)
w      = (1 + cos(π · (1 − t))) / 2        # curva cosseno: 0 na borda, 1 no centro
         # alternativa parabólica: w = 1 − (1 − t)²   (mais "gorda" no topo)
target = base + (max − base) · w           # base=44, max=72
```

Suavização por frame (independente de FPS, usando `dt` do frame clock):

```python
import math

def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))

def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t

def target_size(mx: float, cx: float, base=44.0, mx_size=72.0, radius=140.0) -> float:
    t = clamp(1.0 - abs(mx - cx) / radius, 0.0, 1.0)
    w = (1.0 + math.cos(math.pi * (1.0 - t))) / 2.0
    return base + (mx_size - base) * w

def smooth_factor(dt: float, speed: float = 18.0) -> float:
    """Fator de lerp independente de FPS (decaimento exponencial)."""
    return 1.0 - math.exp(-speed * dt)

# no tick callback:
#   cur[i] = lerp(cur[i], tgt[i], smooth_factor(dt))
#   convergiu = all(abs(cur[i] - tgt[i]) < 0.1 for i in ...)
```

Regras:
- Ao sair do hover, `tgt[i] = base` para todos; o tick continua até convergir e então **retorna `GLib.SOURCE_REMOVE`** (ou `remove_tick_callback`).
- Iniciar o tick apenas em `EventControllerMotion::enter/motion` se não estiver ativo (guardar o `tick_id`).
- `dt` vem de `frame_clock.get_frame_time()` (µs); limitar `dt` a ≤ 0,05 s.
- Os centros `cx_i` são **SEMPRE** os do **layout base** (posições sem escala). Nunca usar posições derivadas dos tamanhos animados, para evitar loop de feedback e jitter. Consequência aceita: ícones vizinhos ampliados podem se sobrepor levemente.
- Redimensionar via `set_size_request`/`Gtk.Image.set_pixel_size`; evitar recarregar ícones a cada frame.

## 3. Sanitização de `Exec=` (`re` + `shlex`)

Field codes da Desktop Entry Spec: `%f %F %u %U %d %D %n %N %i %c %k %v %m` (e `%%` = `%` literal). Sem arquivos/URIs no lançamento direto, todos são removidos; `%i` e `%c` podem ser expandidos opcionalmente.

```python
import re
import shlex

_FIELD_CODE = re.compile(r"%[fFuUdDnNickvm]")

def sanitize_exec(exec_line: str, name: str = "", icon: str = "") -> list[str]:
    """Converte o campo Exec= em argv seguro (sem shell)."""
    if not exec_line:
        return []
    try:
        tokens = shlex.split(exec_line, posix=True)
    except ValueError:
        return []  # aspas desbalanceadas → entrada inválida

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
        tok = tok.replace("%%", "\0")          # protege '%%' literal
        tok = _FIELD_CODE.sub("", tok)         # remove %u %U %f %F ...
        tok = tok.replace("\0", "%")
        if tok:                                # descarta tokens que ficaram vazios
            argv.append(tok)
    return argv
```

Regras:
- Executar com `Gio.Subprocess`/`subprocess.Popen(argv, start_new_session=True)`; **nunca** `shell=True`.
- Se `argv` vazio, não lançar e registrar o erro.
- Testes mínimos: `firefox %u` → `["firefox"]`; `env VAR=1 app --x "%F"` → `["env","VAR=1","app","--x"]`; `sh -c "echo 100%%"` → `["sh","-c","echo 100%"]`.
- Preferir `Gio.DesktopAppInfo.launch_uris_async` quando houver `DesktopAppInfo`; usar `sanitize_exec` como fallback.

## 4. Dependências de sistema (`apt`) e build do `gtk4-layer-shell` para o `install.sh`

> [!IMPORTANT]
> No Ubuntu 24.04 / Pop!_OS 24.04 os pacotes `gir1.2-gtk4layershell-1.0` e `libgtk4-layer-shell0` **NÃO existem** nos repositórios (o `apt` falha). O `gtk4-layer-shell` deve ser **compilado a partir do código-fonte** e instalado em `/usr/local`. Não adicionar esses dois pacotes ao `apt install`.

Pacotes `apt` (lista exata):

```bash
sudo apt update
sudo apt install -y \
    python3-gi python3-gi-cairo gir1.2-gtk-4.0 \
    git meson ninja-build libgtk-4-dev libwayland-dev wayland-protocols \
    gobject-introspection libgirepository1.0-dev
```

Build a partir do fonte:

```bash
git clone https://github.com/wmww/gtk4-layer-shell.git /tmp/gtk4-layer-shell
cd /tmp/gtk4-layer-shell
meson setup build -Dexamples=false -Ddocs=false -Dtests=false -Dvapi=false
ninja -C build
sudo ninja -C build install
sudo ldconfig
```

Descoberta em `/usr/local`: o `.typelib` e a `.so` ficam em `/usr/local/lib/<triplet>/` (ex.: `/usr/local/lib/x86_64-linux-gnu/girepository-1.0`), que pode não estar no caminho de busca do GI. Por isso `src/main.py`, **antes** de `import gi`, deve:
- procurar `/usr/local/lib*/girepository-1.0` e `/usr/local/lib/*/girepository-1.0` e prefixar em `GI_TYPELIB_PATH` (sem duplicar);
- incluir `/usr/local/lib*/libgtk4-layer-shell.so*` entre os candidatos do `ctypes.CDLL` (§1).

Regras do `install.sh`:
- `set -euo pipefail`; checar `python3 --version ≥ 3.12`; checar que a sessão é Wayland (`$XDG_SESSION_TYPE`) com aviso (não erro fatal).
- Instalar via `apt` somente os pacotes listados acima; não usar `pip` para GTK (usar o `PyGObject` do sistema, `python3-gi`).
- Recriar `/tmp/gtk4-layer-shell` (`rm -rf` + clone) a cada execução, para ser idempotente; `sudo ldconfig` após o install; exportar `GI_TYPELIB_PATH` para a verificação final.
- Opcional: criar entrada de autostart em `~/.config/autostart/` e `.desktop` do launcher, apenas com confirmação do usuário.

## 5. Guardrails gerais

- Type hints e docstrings curtas; `logging` (nunca `print`) com nível configurável por `COSMIC_WAVE_DOCK_LOG`.
- Nenhum `time.sleep` ou polling na UI; usar `GLib.idle_add`/`timeout_add` apenas para ações pontuais.
- Todo erro de I/O/parse é capturado e logado; a dock nunca deve crashar por um `.desktop` ruim.
- Sem dependências Python de terceiros além de `PyGObject`.
