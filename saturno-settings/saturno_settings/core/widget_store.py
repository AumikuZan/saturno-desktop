"""Built-in community widget store (Eww `.yuck` + Waybar JSON packs).

Installs curated widgets locally with one click, can import any user `.yuck`
folder, and supports optional remote `index.json` catalog URLs for the Turing
community store on GitHub.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .widget_packs import WIDGETS_DIR, get_widget_pack, is_valid_widget_id

STORE_CONFIG_FILE = Path.home() / ".config" / "saturno-settings" / "widget_store.json"

# Built-in curated templates (Eww .yuck & Waybar JSON) installable offline in 1 click
CURATED_STORE_ITEMS: list[dict[str, Any]] = [
    {
        "id": "eww-syspill",
        "name": "Disco & Uptime",
        "author": "Comunidad Eww",
        "kind": "eww_yuck",
        "description": "Uso de disco raíz y tiempo encendido (Eww .yuck nativo en GTK4).",
        "files": {
            "manifest.json": json.dumps({
                "id": "eww-syspill",
                "name": "Disco & Uptime",
                "author": "Comunidad Eww",
                "version": "1.0.0",
                "format": "eww_yuck",
                "yuck": "eww.yuck",
                "css": "eww.css",
                "description": "Uso de disco y tiempo encendido en .yuck.",
                "default_span": [5, 3],
                "min_span": [4, 2],
                "max_span": [10, 5],
            }, indent=2, ensure_ascii=False) + "\n",
            "eww.yuck": """\
(defpoll disk_pct :interval "30s" :initial "0"
  `df -P / | awk 'NR==2{gsub("%","",$5); print $5}'`)
(defpoll disk_txt :interval "30s" :initial "—"
  `df -h / | awk 'NR==2{print $3 " / " $2}'`)
(defpoll uptime_txt :interval "60s" :initial "—"
  `awk '{m=int($1/60); h=int(m/60); m=m%60; if(h>0) printf "%dh %dm", h, m; else printf "%dm", m}' /proc/uptime`)

(defwidget syspill []
  (box :orientation "v" :spacing 6 :class "eww-card" :valign "center"
    (label :text "EWW · SISTEMA" :class "dw-pack-title" :xalign 0)
    (box :orientation "h" :spacing 8
      (label :text "Disco" :class "dw-sys-label" :xalign 0 :hexpand true)
      (label :text "${disk_txt}" :class "dw-sys-value" :xalign 1))
    (progress :value disk_pct :class "dw-progress")
    (label :text "Encendido: ${uptime_txt}" :class "dw-pack-sub" :xalign 0 :truncate true)))
""",
            "eww.css": """\
window.desktop-widgets-window .dw-pack-eww-syspill .dw-pack-title {
    color: {{ $primary }};
}
""",
        },
    },
    {
        "id": "eww-pomodoro",
        "name": "Pomodoro",
        "author": "Comunidad Eww",
        "kind": "eww_yuck",
        "description": "Temporizador interactivo de 25 min con botones Iniciar / Reiniciar (.yuck).",
        "files": {
            "manifest.json": json.dumps({
                "id": "eww-pomodoro",
                "name": "Pomodoro",
                "author": "Comunidad Eww",
                "version": "1.0.0",
                "format": "eww_yuck",
                "yuck": "eww.yuck",
                "css": "eww.css",
                "description": "Temporizador Pomodoro interactivo de 25 min.",
                "default_span": [5, 3],
                "min_span": [4, 2],
                "max_span": [9, 5],
            }, indent=2, ensure_ascii=False) + "\n",
            "pomodoro.sh": """\
#!/usr/bin/env bash
STATE="${XDG_RUNTIME_DIR:-/tmp}/turing-pomodoro.state"
TOTAL=1500
cmd="${1:-status}"
if [ "$cmd" = "toggle" ]; then
  if [ -f "$STATE" ]; then
    read -r st rem ts < "$STATE"
    if [ "$st" = "run" ]; then
      now=$(date +%s)
      left=$((rem - (now - ts)))
      [ "$left" -lt 0 ] && left=0
      echo "pause $left $now" > "$STATE"
    else
      echo "run $rem $(date +%s)" > "$STATE"
    fi
  else
    echo "run $TOTAL $(date +%s)" > "$STATE"
  fi
  exit 0
elif [ "$cmd" = "reset" ]; then
  echo "pause $TOTAL $(date +%s)" > "$STATE"
  exit 0
fi
if [ ! -f "$STATE" ]; then
  echo "25:00"
  exit 0
fi
read -r st rem ts < "$STATE"
if [ "$st" = "run" ]; then
  now=$(date +%s)
  left=$((rem - (now - ts)))
  [ "$left" -lt 0 ] && left=0
else
  left=$rem
fi
printf "%02d:%02d\\n" $((left / 60)) $((left % 60))
""",
            "eww.yuck": """\
(defpoll pomo_time :interval "1s" :initial "25:00"
  `sh pomodoro.sh status`)

(defwidget pomodoro []
  (box :orientation "v" :spacing 8 :valign "center" :class "eww-pomo"
    (label :text "EWW · POMODORO" :class "dw-pack-title" :xalign 0)
    (label :text "${pomo_time}" :class "dw-pack-value" :xalign 0)
    (box :orientation "h" :spacing 8
      (button :onclick "sh pomodoro.sh toggle" :class "dw-toolbar-btn" "Iniciar / Pausa")
      (button :onclick "sh pomodoro.sh reset" :class "dw-toolbar-btn" "Reiniciar"))))
""",
            "eww.css": """\
window.desktop-widgets-window .dw-pack-eww-pomodoro .dw-pack-title {
    color: {{ $primary }};
}
""",
        },
    },
    {
        "id": "eww-note",
        "name": "Nota rápida",
        "author": "Comunidad Eww",
        "kind": "eww_yuck",
        "description": "Muestra tu nota desde ~/nota.txt en el escritorio (.yuck).",
        "files": {
            "manifest.json": json.dumps({
                "id": "eww-note",
                "name": "Nota rápida",
                "author": "Comunidad Eww",
                "version": "1.0.0",
                "format": "eww_yuck",
                "yuck": "eww.yuck",
                "css": "eww.css",
                "description": "Lee tu nota diaria desde ~/nota.txt.",
                "default_span": [6, 3],
                "min_span": [4, 2],
                "max_span": [12, 6],
            }, indent=2, ensure_ascii=False) + "\n",
            "eww.yuck": """\
(defpoll note_txt :interval "10s" :initial "Edita ~/nota.txt para escribir tu recordatorio."
  `[ -f "$HOME/nota.txt" ] && head -n 4 "$HOME/nota.txt" || echo "Edita ~/nota.txt para escribir tu recordatorio."`)

(defwidget note []
  (box :orientation "v" :spacing 6 :valign "center"
    (label :text "EWW · NOTA RÁPIDA" :class "dw-pack-title" :xalign 0)
    (label :text "${note_txt}" :class "dw-pack-sub" :xalign 0 :wrap true)))
""",
            "eww.css": """\
window.desktop-widgets-window .dw-pack-eww-note .dw-pack-title {
    color: {{ $primary }};
}
""",
        },
    },
]


def list_store_catalog() -> list[dict[str, Any]]:
    """Return store entries annotated with `installed` status."""
    out: list[dict[str, Any]] = []
    for item in CURATED_STORE_ITEMS:
        pid = item["id"]
        out.append({
            **item,
            "installed": get_widget_pack(pid) is not None,
        })
    # Also surface any already-installed community widget not in curated list
    curated_ids = {i["id"] for i in CURATED_STORE_ITEMS}
    if WIDGETS_DIR.is_dir():
        for entry in sorted(WIDGETS_DIR.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or entry.name in curated_ids:
                continue
            pk = get_widget_pack(entry.name)
            if pk is not None:
                out.append({
                    "id": pk.id,
                    "name": pk.name,
                    "author": pk.author,
                    "kind": pk.kind,
                    "description": pk.description,
                    "installed": True,
                    "external": True,
                })
    return out


def install_store_widget(pack_id: str) -> bool:
    """Install a curated Eww/Waybar widget pack into `~/.local/share/turing/widgets/`."""
    item = next((i for i in CURATED_STORE_ITEMS if i["id"] == pack_id), None)
    if item is None or not is_valid_widget_id(pack_id):
        return False
    dest = WIDGETS_DIR / pack_id
    dest.mkdir(parents=True, exist_ok=True)
    for rel_name, content in item["files"].items():
        fpath = dest / rel_name
        fpath.write_text(content, encoding="utf-8")
        if rel_name.endswith(".sh"):
            fpath.chmod(0o755)
    return get_widget_pack(pack_id) is not None


def uninstall_widget_pack(pack_id: str) -> bool:
    clean = str(pack_id or "").strip().lower()
    if not is_valid_widget_id(clean):
        return False
    target = (WIDGETS_DIR / clean).resolve()
    try:
        target.relative_to(WIDGETS_DIR.resolve())
    except ValueError:
        return False
    if not target.is_dir():
        return False
    shutil.rmtree(target)
    return True
