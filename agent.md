# agent.md — COSMIC Wave Dock · Especificação do MVP v1.0

> Documento-fonte de verdade para o desenvolvimento (humano ou IA). Em caso de conflito, `agent.md` e `skills.md` prevalecem sobre qualquer outra suposição.

## 1. Contexto e objetivo

Docks tradicionais (Plank, Cairo-Dock, etc.) dependem de X11 (EWMH, `wnck`, `xdotool`, posicionamento absoluto de janelas). No **Pop!_OS 24.04 LTS com COSMIC Desktop (Wayland)** essas docks quebram: não conseguem se ancorar, reservar espaço ou aparecer corretamente, pois Wayland não permite que clientes posicionem janelas arbitrariamente.

**Objetivo:** entregar uma dock **leve, nativa Wayland**, estilo macOS, com **efeito de zoom parabólico suave (wave magnification)** ao passar o mouse, usando o protocolo `wlr-layer-shell` via `gtk4-layer-shell`.

**Fora de escopo no MVP v1.0:** lista de janelas abertas / indicadores de apps em execução, minimizar/restaurar janelas, múltiplos monitores avançados, temas customizados, auto-hide, pasta de lixeira, drag-and-drop de reordenação.

## 2. Stack obrigatória

| Item | Requisito |
|---|---|
| Linguagem | Python 3.12+ |
| UI | GTK 4 via `PyGObject` (`gi`, `Gtk 4.0`) |
| Wayland shell | `gtk4-layer-shell` (`Gtk4LayerShell 1.0`) |
| Estilo | CSS GTK4 (`src/style.css`) |
| Configuração | JSON em `~/.config/cosmic-wave-dock/config.json` |
| Plataforma alvo | Pop!_OS 24.04 LTS, COSMIC Desktop, Wayland |

## 3. Restrições arquiteturais (estritas)

1. **Proibido** usar: `python-xlib`, `wnck` / `libwnck`, `xdotool`, `PyQt*`, `Tkinter`, ou qualquer outra dependência X11/toolkit alternativo.
2. **Obrigatório** `Gtk4LayerShell`: janela inicializada com `init_for_window`, `set_layer(Layer.TOP)`, ancorada em `Edge.BOTTOM` (sem âncoras esquerda/direita, para centralizar), com margem inferior configurável (padrão 8 px) e `exclusive_zone` **FIXA** = `base_size + 2 × padding_vertical + bottom_margin`. **Proibido** `auto_exclusive_zone_enable`: a área transparente superior usada pelo zoom (até `max_size`) sobrepõe o conteúdo sem empurrar nem causar tremor em janelas maximizadas.
3. **Pré-carregamento** de `libgtk4-layer-shell.so` via `ctypes` antes de importar `Gtk` (ver `skills.md` §1).
4. **Estilo flutuante translúcido** exclusivamente via CSS GTK4 (fundo `rgba`, `border-radius`, borda sutil, sombra). Sem composição manual por Cairo.
5. **CPU ≈ 0% em idle:** nenhum timer/polling contínuo. O tick callback (`add_tick_callback`, ~60 fps, sincronizado com o frame clock) só pode estar ativo durante hover ou transição (animação ainda não convergiu). Ao convergir (|alvo − atual| < ε para todos os ícones) o callback é removido.
6. Nenhuma chamada bloqueante na thread da UI (I/O de disco pesado e lançamento de apps devem ser assíncronos).
7. Separação de responsabilidades: parsing, configuração e UI em módulos distintos, sem dependência circular.

## 4. Requisitos funcionais

### RF-01 — Leitura de `.desktop`
- Varrer `/usr/share/applications/` e `~/.local/share/applications/` (o usuário sobrescreve o sistema pelo mesmo ID).
- Extrair `Name`, `Icon`, `Exec`, `Type=Application`, `NoDisplay`, `Hidden`, `Terminal`; ignorar entradas `NoDisplay=true`/`Hidden=true`.
- Resolver ícone via `Gtk.IconTheme` (fallback: `application-x-executable`).
- Preferir `Gio.DesktopAppInfo` quando possível; o parser próprio deve ser tolerante a arquivos malformados (nunca derrubar a dock).

### RF-02 — Sanitização de `Exec`
- Remover field codes (`%u %U %f %F %i %c %k` etc.) e tratar `%%` → `%` conforme a Desktop Entry Specification, usando `re` + `shlex` (ver `skills.md` §3).
- Nunca executar via `shell=True`. Retornar lista de argumentos.

### RF-03 — Curva de ampliação
- Tamanho base: **44 px**; máximo: **72 px**; raio de influência: **140 px**.
- Fórmula por cosseno/parábola com `lerp` por frame (ver `skills.md` §2).
- Fora do raio, ícones retornam suavemente ao tamanho base ao sair do hover.

### RF-04 — Abertura assíncrona com feedback
- Lançar apps via `Gio.AppInfo.launch` / `Gio.Subprocess` sem bloquear a UI.
- Feedback visual: animação de "bounce"/pulso (CSS class) e estado de "abrindo" por poucos segundos, ou até erro; erros logados e sinalizados visualmente sem travar.

### RF-05 — Menu de contexto (botão direito)
- Sobre um ícone: **Abrir**, **Remover da dock** (se fixado).
- Sobre área vazia / dock: **Configurações** (tamanho base, tamanho máximo, raio, margem inferior, opacidade) e **Adicionar app…** (seletor entre apps `.desktop` detectados para fixar).
- Alterações persistem imediatamente no JSON e aplicam-se sem reiniciar quando possível.

### RF-06 — Configuração persistente
- Criar diretório/arquivo com defaults se ausentes; escrita atômica (arquivo temporário + `os.replace`); validação e *clamp* de valores; JSON corrompido → backup `.bak` e retorno aos defaults.

Esquema:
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

## 5. Estrutura de diretórios planejada

```
cosmic-wave-dock/
├── agent.md
├── skills.md
├── README.md
├── LICENSE
├── install.sh
├── requirements.txt
└── src/
    ├── main.py            # bootstrap: ctypes preload → Gtk.Application → layer-shell
    ├── dock_widget.py     # janela, ícones, animação, hover, menus
    ├── desktop_parser.py  # leitura/sanitização de .desktop
    ├── config_manager.py  # load/save/validate JSON
    └── style.css          # visual translúcido flutuante
```

`requirements.txt`: `PyGObject>=3.48` (as demais libs vêm do `apt`; ver `skills.md` §4).

## 6. Critérios de aceite (QA Gate — Pop!_OS 24.04)

- [ ] `./install.sh` conclui sem erros em instalação limpa do Pop!_OS 24.04.
- [ ] `python3 src/main.py` abre a dock **ancorada na borda inferior**, centralizada, camada TOP, **sem** moldura/decoração de janela comum.
- [ ] `grep -rE "Xlib|wnck|xdotool|PyQt|tkinter" src/` não retorna nada.
- [ ] Log não exibe aviso de que layer-shell não é suportado / janela caiu em fallback.
- [ ] Zoom parabólico suave, sem saltos, de 44 → 72 px, com raio de 140 px; retorno suave ao sair.
- [ ] Idle: `top`/`pidstat` mostra ~0% de CPU com o mouse fora da dock (tick callback removido).
- [ ] Clicar em um ícone abre o app sem congelar a dock, com feedback visual.
- [ ] Entradas `.desktop` com `%u`, `%F`, `%%`, aspas e espaços são executadas corretamente.
- [ ] Menu de contexto: fixar/remover app e alterar configurações persistem após reiniciar.
- [ ] `config.json` ausente ou corrompido não derruba a aplicação.
- [ ] Dock translúcida e flutuante (cantos arredondados, sombra) conforme CSS.
- [ ] Memória residente estável (sem crescimento em 10 min de hover repetido).
