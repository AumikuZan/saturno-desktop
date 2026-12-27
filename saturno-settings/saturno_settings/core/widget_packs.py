"""Community `.turing-widget` pack loader & Waybar/Polybar JSON adapter.

Allows reusing existing Linux status/desktop scripts that emit standard Waybar JSON
(`{"text": "...", "tooltip": "...", "percentage": 0..100, "class": "..."}`) or plain
text directly inside Turing OS's GTK4 24x12 desktop widget grid.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

WIDGETS_DIR = Path.home() / ".local" / "share" / "turing" / "widgets"
PACK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
_TOKEN_RE = re.compile(r"\{\{\s*\$?([A-Za-z0-9_]+)\s*\}\}")
MAX_CSS_BYTES = 128 * 1024


@dataclass(frozen=True)
class WidgetPack:
    id: str
    name: str
    author: str
    version: str
    description: str
    path: Path
    exec_cmd: tuple[str, ...] = ()
    kind: str = "waybar_json"  # "waybar_json" | "eww_yuck"
    yuck_path: Path | None = None
    entry_widget: str | None = None
    interval_sec: int = 30
    default_span: tuple[int, int] = (5, 3)
    min_span: tuple[int, int] = (3, 2)
    max_span: tuple[int, int] = (10, 6)
    css_path: Path | None = None


def is_valid_widget_id(wid: str | None) -> bool:
    return bool(wid and PACK_ID_RE.match(wid))


def _clamp_pair(raw: Any, fallback: tuple[int, int], lo: int = 2, hi: int = 12) -> tuple[int, int]:
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        try:
            return (max(lo, min(hi, int(raw[0]))), max(lo, min(hi, int(raw[1]))))
        except (TypeError, ValueError):
            pass
    return fallback


def _safe_child_file(base: Path, rel: Any) -> Path | None:
    if not isinstance(rel, str) or not rel.strip():
        return None
    p = (base / rel).resolve()
    try:
        p.relative_to(base.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


def _load_pack(pack_dir: Path) -> WidgetPack | None:
    mf = pack_dir / "manifest.json"
    if not mf.is_file():
        return None
    try:
        raw = json.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None

    pid = str(raw.get("id") or pack_dir.name).strip().lower()
    if not is_valid_widget_id(pid):
        return None

    yuck_rel = raw.get("yuck")
    yuck_path = _safe_child_file(pack_dir, yuck_rel) if yuck_rel else (
        _safe_child_file(pack_dir, "eww.yuck") or _safe_child_file(pack_dir, "widget.yuck")
    )
    fmt = str(raw.get("format") or "").strip().lower()
    is_yuck = (fmt == "eww_yuck") or (yuck_path is not None and not raw.get("exec"))

    cmd: tuple[str, ...] = ()
    if not is_yuck:
        exec_raw = raw.get("exec")
        if isinstance(exec_raw, list) and exec_raw and all(isinstance(x, str) for x in exec_raw):
            cmd = tuple(exec_raw)
        elif isinstance(exec_raw, str) and exec_raw.strip():
            cmd = ("sh", "-c", exec_raw.strip())
        else:
            return None

        # Resolve relative script argument safely inside pack_dir when present
        if len(cmd) >= 2 and cmd[0] in ("sh", "bash", "python3") and not cmd[1].startswith("-"):
            script = _safe_child_file(pack_dir, cmd[1])
            if script is None:
                return None
            cmd = (cmd[0], str(script), *cmd[2:])
    elif yuck_path is None:
        return None

    css_path = _safe_child_file(pack_dir, raw.get("css", "style.css")) or _safe_child_file(pack_dir, "eww.css")
    if css_path is not None and css_path.stat().st_size > MAX_CSS_BYTES:
        css_path = None

    min_sp = _clamp_pair(raw.get("min_span"), (3, 2), lo=2, hi=12)
    max_sp = _clamp_pair(raw.get("max_span"), (10, 6), lo=min_sp[0], hi=24)
    def_sp = _clamp_pair(raw.get("default_span"), (5, 3), lo=min_sp[0], hi=max_sp[0])
    def_sp = (max(min_sp[0], min(max_sp[0], def_sp[0])), max(min_sp[1], min(max_sp[1], def_sp[1])))

    try:
        interval = max(5, min(3600, int(raw.get("interval_sec", 30))))
    except (TypeError, ValueError):
        interval = 30

    return WidgetPack(
        id=pid,
        name=str(raw.get("name") or pid).strip()[:40],
        author=str(raw.get("author") or "Comunidad").strip()[:40],
        version=str(raw.get("version") or "1.0.0").strip()[:20],
        description=str(raw.get("description") or "").strip()[:140],
        path=pack_dir.resolve(),
        exec_cmd=cmd,
        kind="eww_yuck" if is_yuck else "waybar_json",
        yuck_path=yuck_path,
        entry_widget=str(raw.get("entry") or "").strip() or None,
        interval_sec=interval,
        default_span=def_sp,
        min_span=min_sp,
        max_span=max_sp,
        css_path=css_path,
    )


def list_widget_packs(widgets_dir: Path = WIDGETS_DIR) -> list[WidgetPack]:
    if not widgets_dir.is_dir():
        return []
    out: list[WidgetPack] = []
    for entry in sorted(widgets_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_dir():
            pk = _load_pack(entry)
            if pk is not None:
                out.append(pk)
    return out


def get_widget_pack(pack_id: str | None, widgets_dir: Path = WIDGETS_DIR) -> WidgetPack | None:
    clean = str(pack_id or "").strip().lower()
    if not is_valid_widget_id(clean):
        return None
    direct = widgets_dir / clean
    if direct.is_dir():
        pk = _load_pack(direct)
        if pk is not None and pk.id == clean:
            return pk
    for pk in list_widget_packs(widgets_dir):
        if pk.id == clean:
            return pk
    return None


def parse_waybar_json_output(stdout: str) -> dict[str, Any]:
    """Parse standard Waybar JSON (`text`, `tooltip`, `percentage`, `alt`, `class`) or plain text."""
    text = (stdout or "").strip()
    if not text:
        return {"text": "—", "tooltip": "", "alt": "", "percentage": None, "css_class": ""}
    first_line = text.splitlines()[0].strip()
    if first_line.startswith("{") and first_line.endswith("}"):
        try:
            data = json.loads(first_line)
            if isinstance(data, dict):
                pct_raw = data.get("percentage")
                pct: float | None = None
                if pct_raw is not None:
                    try:
                        pct = max(0.0, min(100.0, float(pct_raw)))
                    except (TypeError, ValueError):
                        pct = None
                cls = data.get("class", "")
                if isinstance(cls, list):
                    cls = " ".join(str(c) for c in cls)
                return {
                    "text": str(data.get("text") or "—"),
                    "tooltip": str(data.get("tooltip") or ""),
                    "alt": str(data.get("alt") or ""),
                    "percentage": pct,
                    "css_class": str(cls or ""),
                }
        except Exception:
            pass
    lines = text.splitlines()
    return {
        "text": lines[0][:80],
        "tooltip": "\n".join(lines[1:])[:220],
        "alt": "",
        "percentage": None,
        "css_class": "",
    }


def run_widget_pack(pack: WidgetPack, timeout_sec: float = 10.0) -> dict[str, Any]:
    """Execute a widget pack script in a bounded subprocess and parse Waybar JSON."""
    try:
        res = subprocess.run(
            list(pack.exec_cmd),
            cwd=str(pack.path),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        if res.returncode != 0 and not res.stdout.strip():
            return {"text": "Sin datos", "tooltip": (res.stderr or "").strip()[:120], "alt": "", "percentage": None, "css_class": "error"}
        return parse_waybar_json_output(res.stdout)
    except subprocess.TimeoutExpired:
        return {"text": "Timeout", "tooltip": "El script tardó demasiado", "alt": "", "percentage": None, "css_class": "error"}
    except Exception as exc:
        return {"text": "Error", "tooltip": str(exc)[:120], "alt": "", "percentage": None, "css_class": "error"}


def render_widget_css(pack: WidgetPack, tokens: dict[str, str]) -> str:
    if pack.css_path is None or not pack.css_path.is_file():
        return ""
    try:
        raw = pack.css_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    # Strip aggressive Eww GTK3 resets that break GTK4 controls
    cleaned = re.sub(r"all\s*:\s*unset\s*;", "", raw)
    return _TOKEN_RE.sub(lambda m: str(tokens.get(m.group(1), m.group(0))), cleaned)
