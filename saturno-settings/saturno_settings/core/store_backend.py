"""Backend catalog, theme pack installer, live preview staging, and GitHub Eww downloader for Turing Store."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import socket
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .runner import AGS_STATE_DIR, ags_eval
from .theme_packs import (
    THEMES_DIR,
    ThemePack,
    install_theme_pack,
    is_valid_pack_id,
    list_installed_packs,
    uninstall_theme_pack,
)
from .widget_store import CURATED_STORE_ITEMS

WIDGETS_DIR = Path.home() / ".local" / "share" / "turing" / "widgets"
WIDGET_EXAMPLES_DIR = Path("/home/tur/.gemini/antigravity/scratch/turing-os/docs/widgets/examples")
THEME_EXAMPLES_DIR = Path("/home/tur/.gemini/antigravity/scratch/turing-os/docs/themes/examples")
STATE_JSON = AGS_STATE_DIR / "user" / "desktop_widgets.json"
ACTIVE_PACKS_CACHE = AGS_STATE_DIR / "user" / "active_widget_packs"
VISUAL_STYLE_JSON = AGS_STATE_DIR / "user" / "visual_style.json"
PREVIEW_CACHE = Path.home() / ".cache" / "turing" / "eww-previews"
PREVIEW_STAGE = Path.home() / ".cache" / "turing" / "widget-preview-stage"
LOCAL_ADI_PREVIEWS = Path(
    "/home/tur/.gemini/antigravity/brain/681b3ffd-a2cd-4bea-a941-2b9da3d8d068/scratch/adi1090x-widgets/previews"
)
RUST_SOCK = Path(os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")) / "turing-widgets.sock"

GITHUB_HEADERS = {
    "User-Agent": "TuringOS-Store/2.0",
    "Accept": "application/vnd.github+json",
}

RAW_HEADERS = {
    "User-Agent": "TuringOS-Store/2.0",
}

_CURATED_ITEMS_BY_ID: dict[str, dict[str, Any]] = {item["id"]: item for item in CURATED_STORE_ITEMS}


@dataclass(frozen=True)
class ThemeCatalogItem:
    id: str
    name: str
    author: str
    category: str
    summary: str
    description: str
    # (bg, surface, primary, secondary, text)
    palette: tuple[str, str, str, str, str]
    builtin: bool = False
    featured: bool = False
    tags: tuple[str, ...] = ()
    border_radius: int = 16
    disable_glass: bool = False
    preview_path: Path | None = None


@dataclass(frozen=True)
class WidgetSpec:
    id: str
    name: str
    summary: str
    default_span: tuple[int, int]
    custom_chrome: bool
    category: str = "Sistema"
    preview_palette: tuple[str, str, str] = ("#1E222B", "#88C0D0", "#ECEFF4")


@dataclass(frozen=True)
class WidgetCollection:
    id: str
    name: str
    author: str
    repo: str
    category: str
    summary: str
    description: str
    widgets: tuple[WidgetSpec, ...]
    preview_hint: str = ""
    featured: bool = False
    accent: str = "#88C0D0"


@dataclass(frozen=True)
class RepoEntry:
    repo: str
    title: str
    description: str
    stars: int = 0
    tags: tuple[str, ...] = ()


@dataclass
class InstalledFolderInfo:
    id: str
    name: str
    path: Path
    widgets: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Curated Themes (Built-in + Declarative .turing-theme Community Packs)
# ---------------------------------------------------------------------------

CURATED_THEMES: list[ThemeCatalogItem] = [
    ThemeCatalogItem(
        id="default",
        name="Turing Material You",
        author="Equipo Turing OS",
        category="Oficial",
        summary="Colores dinámicos del fondo con Liquid Glass 2.0",
        description=(
            "Estilo oficial de Turing OS. Extrae la paleta tonal Material You de tu fondo de pantalla "
            "y combina superficies translúcidas con refracción Liquid Glass 2.0."
        ),
        palette=("#0F1117", "#1A1D26", "#8AB4F8", "#C58AF9", "#E8EAED"),
        builtin=True,
        featured=True,
        tags=("Material You", "Liquid Glass", "Dinámico"),
        border_radius=16,
    ),
    ThemeCatalogItem(
        id="sekaipop",
        name="SekaiPop",
        author="Equipo Turing OS",
        category="Oficial",
        summary="Bordes de tinta, sombras pop y acentos por unidad",
        description=(
            "Estética vibrante inspirada en keycaps y diseño pop/cómic: contornos marcados de 3px, "
            "sombras duras sin desenfoque y paletas de unidad seleccionables."
        ),
        palette=("#151621", "#222436", "#33CCBB", "#EE1166", "#F8F8F2"),
        builtin=True,
        featured=True,
        tags=("Pop UI", "Keycap", "Vibrante"),
        border_radius=16,
    ),
    ThemeCatalogItem(
        id="catppuccin-mocha",
        name="Catppuccin Mocha",
        author="Comunidad Turing",
        category="Oscuro",
        summary="Pasteles suaves sobre base lavanda nocturna",
        description=(
            "Tema declarativo inspirado en Catppuccin Mocha: contrastes cómodos para sesiones largas, "
            "acentos malva y tarjetas redondeadas con borde sutil."
        ),
        palette=("#1E1E2E", "#313244", "#CBA6F7", "#F5C2E7", "#CDD6F4"),
        featured=True,
        tags=("Pastel", "Suave", "Popular"),
        border_radius=16,
    ),
    ThemeCatalogItem(
        id="nord-frost",
        name="Nord Frost",
        author="Comunidad Turing",
        category="Minimal",
        summary="Paleta ártica azulada, limpia y serena",
        description=(
            "Inspirado en el ártico escandinavo. Combina grises azulados profundos con acentos hielo "
            "que encajan a la perfección con los widgets Nord Dashboard."
        ),
        palette=("#2E3440", "#3B4252", "#88C0D0", "#81A1C1", "#ECEFF4"),
        featured=True,
        tags=("Ártico", "Limpio", "Nord"),
        border_radius=14,
    ),
    ThemeCatalogItem(
        id="tokyo-night",
        name="Tokyo Night",
        author="Comunidad Turing",
        category="Neón",
        summary="Luces urbanas de Tokio en azul eléctrico y violeta",
        description=(
            "Fondo índigo profundo con acentos cian y violeta eléctrico. Ideal para escritorios "
            "Hyprland modernos con widgets minimalistas."
        ),
        palette=("#1A1B26", "#24283B", "#7AA2F7", "#BB9AF7", "#C0CAF5"),
        tags=("Cyber", "Nocturno", "Alto contraste"),
        border_radius=14,
    ),
    ThemeCatalogItem(
        id="rose-pine",
        name="Rosé Pine",
        author="Comunidad Turing",
        category="Elegante",
        summary="Tonos pino oscuro, oro rosado y lavanda suave",
        description=(
            "Estética cálida y sofisticada con superficies oscuras aterciopeladas y detalles en "
            "oro rosado, espuma marina e iris."
        ),
        palette=("#191724", "#26233A", "#EBBCBA", "#C4A7E7", "#E0DEF4"),
        tags=("Cálido", "Elegante", "Aterciopelado"),
        border_radius=18,
    ),
    ThemeCatalogItem(
        id="gruvbox-warm",
        name="Gruvbox Warm",
        author="Comunidad Turing",
        category="Retro",
        summary="Estética retro terrosa con acentos ámbar y oliva",
        description=(
            "Colores cálidos de inspiración retro que reducen la fatiga visual con tonos carbón, "
            "naranja ámbar y verde musgo."
        ),
        palette=("#282828", "#3C3836", "#FE8019", "#FABD2F", "#EBDBB2"),
        tags=("Retro", "Cálido", "Clásico"),
        border_radius=12,
    ),
    ThemeCatalogItem(
        id="dracula-neon",
        name="Dracula Neon",
        author="Comunidad Turing",
        category="Neón",
        summary="Púrpura eléctrico, rosa neón y verde menta",
        description=(
            "Contraste clásico de Dracula adaptado a GTK4 y barras de Turing OS con bordes luminosos "
            "y acentos vibrantes."
        ),
        palette=("#282A36", "#44475A", "#BD93F9", "#FF79C6", "#F8F8F2"),
        tags=("Vibrante", "Contraste", "Clásico"),
        border_radius=14,
    ),
]


# ---------------------------------------------------------------------------
# Curated Widget Collections & Built-in Widgets
# ---------------------------------------------------------------------------

BUILTIN_WIDGETS: list[WidgetSpec] = [
    WidgetSpec(
        id="clock",
        name="Reloj Turing",
        summary="Hora y fecha en tiempo real con tipografía limpia",
        default_span=(6, 4),
        custom_chrome=False,
        category="Reloj y Sistema",
        preview_palette=("#181B24", "#8AB4F8", "#E8EAED"),
    ),
    WidgetSpec(
        id="music",
        name="Reproductor MPRIS",
        summary="Carátula, pista actual y controles multimedia",
        default_span=(6, 4),
        custom_chrome=False,
        category="Multimedia",
        preview_palette=("#1B1826", "#C58AF9", "#F1E8FF"),
    ),
    WidgetSpec(
        id="sysmon",
        name="Monitor de Sistema",
        summary="CPU, memoria RAM y temperatura en tiempo real",
        default_span=(5, 4),
        custom_chrome=False,
        category="Reloj y Sistema",
        preview_palette=("#172026", "#66D9EF", "#E6F4F1"),
    ),
]

WIDGET_COLLECTIONS: list[WidgetCollection] = [
    WidgetCollection(
        id="nord-dashboard",
        name="Nord Dashboard",
        author="adi1090x",
        repo="adi1090x/widgets",
        category="Reloj y Sistema",
        summary="Reloj escalonado, Uptime y Barras de sistema (#2E3440)",
        description=(
            "Colección clásica Nord Dashboard de adi1090x/widgets adaptada a Turing OS. "
            "Incluye 3 widgets Eww listos para previsualizar, descargar y arrastrar al escritorio."
        ),
        widgets=(
            WidgetSpec("eww-nord-clock", "Nord Clock", "Reloj escalonado estilo Nord", (5, 2), True, "Reloj y Sistema", ("#2E3440", "#88C0D0", "#ECEFF4")),
            WidgetSpec("eww-nord-uptime", "Nord Uptime", "Tiempo encendido del equipo", (5, 2), True, "Reloj y Sistema", ("#2E3440", "#A3BE8C", "#ECEFF4")),
            WidgetSpec("eww-nord-system", "Nord System", "Barras de CPU, RAM y almacenamiento", (5, 3), True, "Reloj y Sistema", ("#2E3440", "#BF616A", "#ECEFF4")),
        ),
        preview_hint="dashboard.png",
        featured=True,
        accent="#88C0D0",
    ),
    WidgetCollection(
        id="arin",
        name="Arin",
        author="adi1090x",
        repo="adi1090x/widgets",
        category="Reloj y Sistema",
        summary="Anillos circulares Cairo para CPU, RAM y Disco (#F5EEE6)",
        description=(
            "Tema Arin de adi1090x/widgets con anillos circulares nativos en Cairo. "
            "Compatible con modo Original, Sistema, SekaiPop o Liquid Glass 2.0."
        ),
        widgets=(
            WidgetSpec("eww-arin-resources", "Arin Recursos", "Anillos circulares CPU / RAM / Disco", (8, 3), True, "Reloj y Sistema", ("#F5EEE6", "#D08770", "#2E3440")),
        ),
        preview_hint="arin.png",
        featured=True,
        accent="#D08770",
    ),
    WidgetCollection(
        id="turing-comunidad",
        name="Turing Comunidad",
        author="Comunidad Turing",
        repo="turing-os",
        category="Productividad",
        summary="Clima local, Disco y Uptime, Pomodoro 25:00 y Nota rápida",
        description=(
            "Utilidades ligeras en Waybar JSON y Eww .yuck listas para usar sin dependencias extra. "
            "Puedes instalar toda la carpeta o descargar solo el widget que prefieras."
        ),
        widgets=(
            WidgetSpec("wttr-weather", "Clima (wttr.in)", "Pronóstico local automático en vivo", (7, 3), False, "Comunidad", ("#1B2432", "#64B5F6", "#E3F2FD")),
            WidgetSpec("eww-syspill", "Disco y Uptime", "Uso de disco raíz y tiempo activo", (5, 3), False, "Reloj y Sistema", ("#1D222B", "#81C784", "#E8F5E9")),
            WidgetSpec("eww-pomodoro", "Pomodoro 25:00", "Temporizador interactivo Iniciar / Pausa", (5, 3), False, "Productividad", ("#291D24", "#F06292", "#FCE4EC")),
            WidgetSpec("eww-note", "Nota rápida", "Muestra tus recordatorios desde ~/nota.txt", (6, 3), False, "Productividad", ("#26231B", "#FFD54F", "#FFF8E1")),
        ),
        featured=True,
        accent="#BA68C8",
    ),
]

CURATED_REPOS: list[RepoEntry] = [
    RepoEntry("adi1090x/widgets", "adi1090x / widgets", "Colección clásica Arin & Nord Dashboard para Eww.", 2400, ("Dashboard", "Clásico")),
    RepoEntry("rxyhn/yoru", "rxyhn / yoru", "Dotfiles con widgets Eww minimalistas oscuros para Hyprland.", 1800, ("Minimal", "Oscuro")),
    RepoEntry("gh0stzk/dotfiles", "gh0stzk / dotfiles", "Colección comunitaria Eww (música, dashboard, calendario).", 4100, ("Música", "Dashboard")),
    RepoEntry("end-4/dots-hyprland", "end-4 / dots-hyprland", "Referencia popular de paneles y widgets para Hyprland.", 5500, ("Hyprland", "Material")),
    RepoEntry("elkowar/eww", "elkowar / eww", "Repositorio oficial de ElKowar's Wacky Widgets con ejemplos.", 10200, ("Oficial", "Ejemplos")),
    RepoEntry("syndrizzle/hotfiles", "syndrizzle / hotfiles", "Colección creativa de widgets Eww para escritorio.", 950, ("Escritorio", "Widgets")),
]


# ---------------------------------------------------------------------------
# Desktop Widgets Daemon IPC & State Helpers
# ---------------------------------------------------------------------------


def notify_rust_widgets(cmd: str = "reload") -> None:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.4)
            s.connect(str(RUST_SOCK))
            s.sendall((json.dumps({"cmd": cmd}) + "\n").encode("utf-8"))
            s.recv(128)
    except OSError:
        pass


def load_desktop_state() -> dict[str, Any]:
    try:
        return json.loads(STATE_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"enabled": True, "cols": 24, "rows": 12, "widgets": []}


def save_desktop_state(data: dict[str, Any]) -> None:
    STATE_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(STATE_JSON)
    notify_rust_widgets("reload")


def _rects_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return not (a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1])


def find_free_placement(
    state: dict[str, Any],
    cs: int,
    rs: int,
    min_cs: int = 3,
    min_rs: int = 2,
) -> tuple[int, int, int, int] | None:
    """Find a non-overlapping (col, row, colSpan, rowSpan), shrinking down to min span if needed."""
    cols = int(state.get("cols", 24))
    rows = int(state.get("rows", 12))
    widgets = state.get("widgets", [])
    occupied = [
        (int(w.get("col", 0)), int(w.get("row", 0)), int(w.get("colSpan", 4)), int(w.get("rowSpan", 3)))
        for w in widgets
    ]

    # Try requested span first, then progressively smaller spans down to (min_cs, min_rs)
    candidate_spans: list[tuple[int, int]] = []
    for try_rs in range(rs, min(rs, min_rs) - 1, -1):
        for try_cs in range(cs, min(cs, min_cs) - 1, -1):
            sp = (max(2, min(cols, try_cs)), max(2, min(rows, try_rs)))
            if sp not in candidate_spans:
                candidate_spans.append(sp)

    for try_cs, try_rs in candidate_spans:
        for r in range(0, max(1, rows - try_rs + 1)):
            for c in range(0, max(1, cols - try_cs + 1)):
                cand = (c, r, try_cs, try_rs)
                if not any(_rects_overlap(cand, occ) for occ in occupied):
                    return cand
    return None


def find_free_slot(state: dict[str, Any], cs: int, rs: int) -> tuple[int, int]:
    found = find_free_placement(state, cs, rs)
    return (found[0], found[1]) if found is not None else (0, 0)


def _snapshot_pack_for_active_desktop(pack_id: str, src_dir: Path | None = None) -> None:
    """Cache an active widget pack into ACTIVE_PACKS_CACHE so deleting its store folder never kills active widgets."""
    source = src_dir if (src_dir and (src_dir / "manifest.json").is_file()) else find_installed_widget_dir(pack_id)
    if source is None or not (source / "manifest.json").is_file():
        return
    ACTIVE_PACKS_CACHE.mkdir(parents=True, exist_ok=True)
    dst = ACTIVE_PACKS_CACHE / pack_id
    if dst.resolve() == source.resolve():
        return
    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(source, dst)


def add_widget_to_desktop(kind: str, span: tuple[int, int], custom_chrome: bool = False) -> str | None:
    state = load_desktop_state()
    placement = find_free_placement(state, span[0], span[1])
    if placement is None:
        return None
    c, r, cs, rs = placement
    if kind.startswith("pack:"):
        _snapshot_pack_for_active_desktop(kind.split(":", 1)[1])
    prefix = kind.replace(":", "-")
    existing = {w.get("id") for w in state.get("widgets", [])}
    n = 1
    while f"{prefix}-{n}" in existing:
        n += 1
    wid = f"{prefix}-{n}"
    state.setdefault("widgets", []).append(
        {
            "id": wid,
            "type": kind,
            "col": c,
            "row": r,
            "colSpan": cs,
            "rowSpan": rs,
            "config": {"style_mode": "original" if custom_chrome else "system"},
        }
    )
    save_desktop_state(state)
    return wid


# ---------------------------------------------------------------------------
# Theme Management (Built-in + Curated + Custom .turing-theme Packs)
# ---------------------------------------------------------------------------


def current_visual_style() -> str:
    try:
        return str(json.loads(VISUAL_STYLE_JSON.read_text(encoding="utf-8")).get("style", "default")).strip().lower()
    except Exception:
        return "default"


def is_theme_installed(theme_id: str) -> bool:
    if theme_id in ("default", "sekaipop"):
        return True
    return (THEMES_DIR / theme_id / "manifest.json").is_file()


def get_all_themes() -> list[ThemeCatalogItem]:
    """Return curated themes plus any user-imported community `.turing-theme` packs."""
    items = list(CURATED_THEMES)
    known = {t.id for t in items}
    for pack in list_installed_packs():
        if pack.id in known:
            continue
        items.append(
            ThemeCatalogItem(
                id=pack.id,
                name=pack.name,
                author=pack.author,
                category="Importado",
                summary=pack.description or "Tema comunitario .turing-theme instalado",
                description=pack.description or f"Paquete de tema instalado en {pack.path}.",
                palette=("#1A1C24", "#272A36", "#8AB4F8", "#C58AF9", "#ECEFF4"),
                builtin=False,
                tags=("Comunidad", "Animado") if pack.has_animations else ("Comunidad",),
                disable_glass=pack.disable_glass,
                preview_path=pack.preview,
            )
        )
    return items


def _generate_curated_theme_css(item: ThemeCatalogItem) -> tuple[str, str]:
    bg, surface, primary, secondary, text = item.palette
    r = item.border_radius
    saturno_css = f"""\
/* Turing Store Declarative Theme Pack: {item.name} */
window.saturno-window {{
    background-color: {bg};
    color: {text};
}}

window.saturno-window .saturno-sidebar {{
    background-color: {bg};
    border-right: 1px solid alpha({primary}, 0.16);
}}

window.saturno-window .saturno-detail-pane {{
    background-color: {bg};
}}

window.saturno-window .card,
window.saturno-window preferencesgroup list,
window.saturno-window list.boxed-list {{
    background-color: {surface};
    color: {text};
    border-radius: {r}px;
    border: 1px solid alpha({primary}, 0.18);
}}

window.saturno-window button.suggested-action {{
    background-color: {primary};
    color: {bg};
    font-weight: 700;
}}

window.saturno-window button.suggested-action:hover {{
    background-color: {secondary};
}}

window.saturno-window switch:checked {{
    background-color: {primary};
}}

window.saturno-window .navigation-sidebar row:selected {{
    background-color: alpha({primary}, 0.22);
    color: {primary};
}}
"""
    ags_css = f"""\
/* AGS Theme Pack: {item.name} */
.bar-bg, .osd-bg, .popup-bg {{
    background-color: alpha({bg}, 0.90);
    color: {text};
    border: 1px solid alpha({primary}, 0.28);
    border-radius: {r}px;
}}

.accent-bg {{
    background-color: {primary};
    color: {bg};
}}
"""
    return saturno_css, ags_css


def install_curated_theme(item: ThemeCatalogItem) -> Path | None:
    """Materialize a curated theme as a valid declarative `.turing-theme` folder."""
    if item.builtin:
        return None
    dest = THEMES_DIR / item.id
    if (dest / "manifest.json").is_file():
        return dest
    src_example = THEME_EXAMPLES_DIR / item.id
    if src_example.is_dir() and (src_example / "manifest.json").is_file():
        THEMES_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src_example, dest)
        return dest

    dest.mkdir(parents=True, exist_ok=True)
    saturno_css, ags_css = _generate_curated_theme_css(item)
    (dest / "saturno.css").write_text(saturno_css, encoding="utf-8")
    (dest / "ags.css").write_text(ags_css, encoding="utf-8")
    manifest = {
        "id": item.id,
        "name": item.name,
        "author": item.author,
        "version": "1.0.0",
        "description": item.summary,
        "saturno_css": "saturno.css",
        "ags_css": "ags.css",
        "disable_glass": item.disable_glass,
        "border_radius": item.border_radius,
        "palette": {
            "background": item.palette[0],
            "surfaceContainerHigh": item.palette[1],
            "primary": item.palette[2],
            "tertiary": item.palette[3],
            "onSurface": item.palette[4],
            "onPrimary": item.palette[0],
        },
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return dest


def apply_theme_item(item: ThemeCatalogItem, theme_manager: Any = None) -> None:
    """Install (if needed) and apply a theme across Saturno, AGS, Hyprland, and Turing Widgets."""
    if not item.builtin and not is_theme_installed(item.id):
        install_curated_theme(item)

    VISUAL_STYLE_JSON.parent.mkdir(parents=True, exist_ok=True)
    try:
        cur = json.loads(VISUAL_STYLE_JSON.read_text(encoding="utf-8"))
        if not isinstance(cur, dict):
            cur = {"style": "default", "unit": "auto"}
    except Exception:
        cur = {"style": "default", "unit": "auto"}
    cur["style"] = item.id
    VISUAL_STYLE_JSON.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")

    if theme_manager is not None:
        try:
            theme_manager.apply()
        except Exception:
            pass

    try:
        from ..modules.color_theme import apply_hypr_visual_style

        apply_hypr_visual_style(item.id)
    except Exception:
        pass

    ags_eval(f"globalThis.setVisualStyle && globalThis.setVisualStyle('{item.id}')", async_call=True)
    notify_rust_widgets("reload")


def remove_theme_item(theme_id: str, theme_manager: Any = None) -> bool:
    if theme_id in ("default", "sekaipop"):
        return False
    was_active = current_visual_style() == theme_id
    ok = uninstall_theme_pack(theme_id)
    if ok and was_active:
        apply_theme_item(CURATED_THEMES[0], theme_manager=theme_manager)
    return ok


def import_theme_archive(path: Path) -> ThemePack:
    return install_theme_pack(path)


# ---------------------------------------------------------------------------
# Local & Curated Widget Installation + Preview Staging
# ---------------------------------------------------------------------------


def find_collection_preview(hint: str) -> Path | None:
    if not hint:
        return None
    for cand in (PREVIEW_CACHE / "adi1090x__widgets" / hint, LOCAL_ADI_PREVIEWS / hint):
        if cand.is_file():
            return cand
    return None


def find_installed_widget_dir(wid: str) -> Path | None:
    """Find an installed widget directory either flat or inside any collection folder."""
    if not WIDGETS_DIR.is_dir():
        return None
    direct = WIDGETS_DIR / wid
    if (direct / "manifest.json").is_file():
        return direct
    for entry in WIDGETS_DIR.iterdir():
        if entry.is_dir():
            cand = entry / wid
            if (cand / "manifest.json").is_file():
                return cand
    return None


def is_widget_installed(wid: str) -> bool:
    return find_installed_widget_dir(wid) is not None


def is_collection_installed(col: WidgetCollection) -> bool:
    folder = WIDGETS_DIR / col.id
    if not folder.is_dir():
        return False
    return all((folder / w.id / "manifest.json").is_file() for w in col.widgets)


def installed_count_in_collection(col: WidgetCollection) -> int:
    return sum(1 for w in col.widgets if is_widget_installed(w.id))


def _write_curated_widget_to_dir(wid: str, dst: Path, collection_name: str | None = None) -> bool:
    """Copy a curated widget from WIDGET_EXAMPLES_DIR or materialize it from CURATED_STORE_ITEMS."""
    src = WIDGET_EXAMPLES_DIR / wid
    if src.is_dir() and (src / "manifest.json").is_file():
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
    elif wid in _CURATED_ITEMS_BY_ID:
        item = _CURATED_ITEMS_BY_ID[wid]
        if dst.exists():
            shutil.rmtree(dst)
        dst.mkdir(parents=True, exist_ok=True)
        for rel_name, content in item["files"].items():
            fpath = dst / rel_name
            fpath.parent.mkdir(parents=True, exist_ok=True)
            fpath.write_text(content, encoding="utf-8")
            if rel_name.endswith((".sh", ".py")):
                fpath.chmod(0o755)
    else:
        return False

    mf = dst / "manifest.json"
    if mf.is_file() and collection_name:
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
            data["collection"] = collection_name
            mf.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except (OSError, json.JSONDecodeError):
            pass
    for script in dst.rglob("*.sh"):
        try:
            script.chmod(0o755)
        except OSError:
            pass
    return mf.is_file()


def install_single_curated_widget(col: WidgetCollection, widget: WidgetSpec) -> bool:
    folder = WIDGETS_DIR / col.id
    folder.mkdir(parents=True, exist_ok=True)
    ok = _write_curated_widget_to_dir(widget.id, folder / widget.id, collection_name=col.name)
    if ok:
        notify_rust_widgets("reload")
    return ok


def install_collection(col: WidgetCollection) -> int:
    folder = WIDGETS_DIR / col.id
    folder.mkdir(parents=True, exist_ok=True)
    installed = 0
    for w in col.widgets:
        if _write_curated_widget_to_dir(w.id, folder / w.id, collection_name=col.name):
            installed += 1
    notify_rust_widgets("reload")
    return installed


def _preserve_active_packs_before_folder_delete(folder: Path) -> None:
    """Snapshot any pack in `folder` currently placed on the desktop before removing the folder."""
    state = load_desktop_state()
    active_types = {str(w.get("type") or "") for w in state.get("widgets", [])}
    if (folder / "manifest.json").is_file():
        try:
            pid = str(json.loads((folder / "manifest.json").read_text(encoding="utf-8")).get("id") or folder.name).strip().lower()
        except Exception:
            pid = folder.name.lower()
        if f"pack:{pid}" in active_types:
            _snapshot_pack_for_active_desktop(pid, src_dir=folder)
    elif folder.is_dir():
        for sub in folder.iterdir():
            if sub.is_dir() and (sub / "manifest.json").is_file():
                try:
                    pid = str(json.loads((sub / "manifest.json").read_text(encoding="utf-8")).get("id") or sub.name).strip().lower()
                except Exception:
                    pid = sub.name.lower()
                if f"pack:{pid}" in active_types:
                    _snapshot_pack_for_active_desktop(pid, src_dir=sub)


def uninstall_collection(col: WidgetCollection) -> None:
    folder = WIDGETS_DIR / col.id
    if folder.is_dir():
        _preserve_active_packs_before_folder_delete(folder)
        shutil.rmtree(folder)
    notify_rust_widgets("reload")


def uninstall_widget_folder(folder: Path) -> None:
    if folder.is_dir():
        _preserve_active_packs_before_folder_delete(folder)
        shutil.rmtree(folder)
    notify_rust_widgets("reload")


def stage_curated_widget_for_preview(wid: str) -> Path | None:
    """Return a ready directory containing the widget's files so it can be previewed live before installing."""
    existing = find_installed_widget_dir(wid)
    if existing is not None:
        return existing
    src = WIDGET_EXAMPLES_DIR / wid
    if src.is_dir() and (src / "manifest.json").is_file():
        return src
    if wid in _CURATED_ITEMS_BY_ID:
        dst = PREVIEW_STAGE / wid
        if not (dst / "manifest.json").is_file():
            _write_curated_widget_to_dir(wid, dst)
        return dst if (dst / "manifest.json").is_file() else None
    return None


def list_installed_widget_folders() -> list[InstalledFolderInfo]:
    if not WIDGETS_DIR.is_dir():
        return []
    out: list[InstalledFolderInfo] = []
    for entry in sorted(WIDGETS_DIR.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        widgets: list[dict[str, Any]] = []
        if (entry / "manifest.json").is_file():
            try:
                mf = json.loads((entry / "manifest.json").read_text(encoding="utf-8"))
                widgets.append({**mf, "_dir": entry})
            except Exception:
                pass
        else:
            for sub in sorted(entry.iterdir(), key=lambda p: p.name.lower()):
                if sub.is_dir() and (sub / "manifest.json").is_file():
                    try:
                        mf = json.loads((sub / "manifest.json").read_text(encoding="utf-8"))
                        widgets.append({**mf, "_dir": sub})
                    except Exception:
                        pass
        if widgets:
            label = str(widgets[0].get("collection") or entry.name)
            out.append(InstalledFolderInfo(id=entry.name, name=label, path=entry, widgets=widgets))
    return out


# ---------------------------------------------------------------------------
# GitHub Eww Explorer, README Screenshot Extractor & ZIP Fallback Downloader
# ---------------------------------------------------------------------------


def _http_json(url: str, timeout: float = 9.0) -> Any:
    req = urllib.request.Request(url, headers=GITHUB_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_bytes(url: str, timeout: float = 12.0, max_bytes: int = 25 * 1024 * 1024) -> bytes:
    req = urllib.request.Request(url, headers=RAW_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("Archivo remoto demasiado grande")
        return data


def search_github_repos(query: str) -> tuple[list[RepoEntry], str | None]:
    raw = query.strip()
    clean_direct = re.sub(r"^https?://github\.com/", "", raw).removesuffix(".git").strip("/")
    if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", clean_direct):
        try:
            it = _http_json(f"https://api.github.com/repos/{clean_direct}", timeout=8.0)
            if isinstance(it, dict) and it.get("full_name"):
                return (
                    [
                        RepoEntry(
                            str(it["full_name"]),
                            str(it["full_name"]),
                            str(it.get("description") or "Repositorio comunitario de Eww").strip(),
                            int(it.get("stargazers_count") or 0),
                        )
                    ],
                    None,
                )
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            # Allow inspecting directly via archive fallback even if API failed!
            return (
                [
                    RepoEntry(
                        clean_direct,
                        clean_direct,
                        "Acceso directo al repositorio (modo descarga directa).",
                        0,
                    )
                ],
                None,
            )

    q = raw or "eww widgets"
    if "eww" not in q.lower():
        q = f"eww {q}"
    url = (
        "https://api.github.com/search/repositories?q="
        + urllib.parse.quote(q)
        + "&sort=stars&order=desc&per_page=12"
    )
    try:
        data = _http_json(url, timeout=9.0)
        items = data.get("items", []) if isinstance(data, dict) else []
        out: list[RepoEntry] = []
        for it in items:
            full = str(it.get("full_name", "")).strip()
            if full:
                out.append(
                    RepoEntry(
                        full,
                        full,
                        str(it.get("description") or "Repositorio comunitario de Eww").strip(),
                        int(it.get("stargazers_count") or 0),
                    )
                )
        return (out, None)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return ([], f"No se pudo consultar la búsqueda de GitHub ({exc}). Puedes pegar usuario/repo directamente.")


_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_HTML_IMG_RE = re.compile(r"<img[^>]+src=[\"']([^\"']+)[\"']", re.IGNORECASE)
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
_SKIP_IMG_HOSTS = ("img.shields.io", "shields.io", "badgen.net", "komarev.com", "github-readme-stats")


def _extract_readme_image_urls(readme_text: str, repo: str, branch: str) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for match in list(_MD_IMG_RE.finditer(readme_text)) + list(_HTML_IMG_RE.finditer(readme_text)):
        raw_u = match.group(1).strip().strip("<>")
        if not raw_u or raw_u.startswith("data:"):
            continue
        low = raw_u.lower()
        if any(h in low for h in _SKIP_IMG_HOSTS) or low.endswith(".svg"):
            continue
        if raw_u.startswith("http://") or raw_u.startswith("https://"):
            # Convert github.com/owner/repo/blob/branch/path to raw.githubusercontent.com
            m_blob = re.match(r"^https?://github\.com/([^/]+/[^/]+)/blob/([^/]+)/(.+)$", raw_u)
            if m_blob:
                raw_u = f"https://raw.githubusercontent.com/{m_blob.group(1)}/{m_blob.group(2)}/{m_blob.group(3)}"
            final = raw_u
        else:
            rel = raw_u.lstrip("./").lstrip("/")
            if not rel.lower().endswith(_IMAGE_EXTS):
                continue
            final = f"https://raw.githubusercontent.com/{repo}/{branch}/{urllib.parse.quote(rel)}"
        if final not in seen:
            seen.add(final)
            urls.append(final)
    return urls


def _collect_yuck_from_paths(paths: list[str], branch: str, zip_path: Path | None = None, zip_prefix: str = "") -> list[dict[str, Any]]:
    scss_by_dir: dict[str, str] = {}
    scripts_by_dir: dict[str, list[str]] = {}
    for p in paths:
        low = p.lower()
        parent = str(Path(p).parent)
        if low.endswith(("eww.scss", "eww.css")):
            scss_by_dir[parent] = p
        elif low.endswith((".sh", ".py")):
            scripts_by_dir.setdefault(parent, []).append(p)
            # Also associate scripts/ child folder with its parent widget dir
            gp = str(Path(p).parent.parent)
            if Path(p).parent.name.lower() in ("scripts", "bin", "src"):
                scripts_by_dir.setdefault(gp, []).append(p)

    yuck_files: list[dict[str, Any]] = []
    for p in paths:
        if p.lower().endswith(".yuck"):
            parent = str(Path(p).parent)
            entry: dict[str, Any] = {
                "path": p,
                "scss": scss_by_dir.get(parent),
                "scripts": scripts_by_dir.get(parent, [])[:12],
                "branch": branch,
            }
            if zip_path is not None:
                entry["zip_path"] = str(zip_path)
                entry["zip_prefix"] = zip_prefix
            yuck_files.append(entry)
    return yuck_files


def _download_repo_zip(repo: str, dest_dir: Path) -> Path | None:
    zip_cache = dest_dir / "repo_archive.zip"
    if zip_cache.is_file() and zip_cache.stat().st_size > 200:
        return zip_cache
    for url in (
        f"https://github.com/{repo}/archive/HEAD.zip",
        f"https://codeload.github.com/{repo}/zip/refs/heads/main",
        f"https://codeload.github.com/{repo}/zip/refs/heads/master",
    ):
        try:
            data = _http_bytes(url, timeout=18.0, max_bytes=35 * 1024 * 1024)
            if data[:2] == b"PK":
                zip_cache.write_bytes(data)
                return zip_cache
        except Exception:
            continue
    return None


def inspect_github_repo(repo: str) -> dict[str, Any]:
    """Inspect a GitHub repo for screenshots (tree + README) and `.yuck` widgets, with ZIP fallback."""
    dest_dir = PREVIEW_CACHE / repo.replace("/", "__")
    dest_dir.mkdir(parents=True, exist_ok=True)
    previews: list[tuple[str, Path]] = []
    yuck_files: list[dict[str, Any]] = []
    default_branch = "main"
    used_fallback = False

    if repo == "adi1090x/widgets" and LOCAL_ADI_PREVIEWS.is_dir():
        for img in sorted(LOCAL_ADI_PREVIEWS.iterdir()):
            if img.suffix.lower() in _IMAGE_EXTS:
                out = dest_dir / img.name
                if not out.is_file():
                    shutil.copy2(img, out)
                previews.append((img.name, out))

    tree_ok = False
    readme_rel: str | None = None
    try:
        meta = _http_json(f"https://api.github.com/repos/{repo}", timeout=8.0)
        if isinstance(meta, dict):
            default_branch = str(meta.get("default_branch") or "main")
        tree = _http_json(
            f"https://api.github.com/repos/{repo}/git/trees/{default_branch}?recursive=1",
            timeout=10.0,
        )
        entries = tree.get("tree", []) if isinstance(tree, dict) else []
        if entries:
            tree_ok = True
            file_paths = [str(e.get("path", "")) for e in entries if e.get("type") in (None, "blob")]
            yuck_files = _collect_yuck_from_paths(file_paths, default_branch)

            img_candidates: list[str] = []
            for p in file_paths:
                low = p.lower()
                if low in ("readme.md", "readme.org", "readme"):
                    readme_rel = p
                elif (
                    low.endswith(_IMAGE_EXTS)
                    and any(
                        k in low
                        for k in ("preview", "screenshot", "showcase", "demo", "rice", "bar", "widget", "assets", "images", "img", "pics")
                    )
                ):
                    img_candidates.append(p)

            if not previews:
                for idx, p in enumerate(img_candidates[:6]):
                    fname = f"tree_{idx}_{Path(p).name}"
                    out = dest_dir / fname
                    if not out.is_file():
                        raw_url = f"https://raw.githubusercontent.com/{repo}/{default_branch}/{urllib.parse.quote(p)}"
                        try:
                            out.write_bytes(_http_bytes(raw_url, timeout=10.0, max_bytes=8 * 1024 * 1024))
                        except Exception:
                            continue
                    if out.is_file() and out.stat().st_size > 512:
                        previews.append((Path(p).name, out))
    except Exception:
        tree_ok = False

    # Extract screenshots from README.md if we still have fewer than 2 previews
    if len(previews) < 2:
        readme_text = ""
        for cand in ([readme_rel] if readme_rel else ["README.md", "readme.md"]):
            try:
                raw_url = f"https://raw.githubusercontent.com/{repo}/{default_branch}/{urllib.parse.quote(cand)}"
                readme_text = _http_bytes(raw_url, timeout=8.0, max_bytes=512 * 1024).decode("utf-8", errors="ignore")
                if readme_text:
                    break
            except Exception:
                continue
        if readme_text:
            for idx, img_url in enumerate(_extract_readme_image_urls(readme_text, repo, default_branch)[:5]):
                ext = Path(urllib.parse.urlparse(img_url).path).suffix.lower()
                if ext not in _IMAGE_EXTS:
                    ext = ".png"
                out = dest_dir / f"readme_{idx}{ext}"
                if not out.is_file():
                    try:
                        data = _http_bytes(img_url, timeout=10.0, max_bytes=8 * 1024 * 1024)
                        if len(data) > 1024:
                            out.write_bytes(data)
                    except Exception:
                        continue
                if out.is_file() and out.stat().st_size > 1024:
                    previews.append((f"Captura {idx + 1}", out))

    # Fallback: download HEAD.zip directly (no GitHub API quota required!)
    if not tree_ok or not yuck_files:
        zip_path = _download_repo_zip(repo, dest_dir)
        if zip_path is not None:
            used_fallback = True
            try:
                with zipfile.ZipFile(zip_path, "r") as zf:
                    names = [n for n in zf.namelist() if not n.endswith("/")]
                    prefix = names[0].split("/")[0] + "/" if names and "/" in names[0] else ""
                    rel_paths = [n[len(prefix):] if prefix and n.startswith(prefix) else n for n in names]
                    yuck_files = _collect_yuck_from_paths(rel_paths, default_branch, zip_path=zip_path, zip_prefix=prefix)
                    if not previews:
                        img_idx = 0
                        for n, rel in zip(names, rel_paths):
                            if img_idx >= 5:
                                break
                            if rel.lower().endswith(_IMAGE_EXTS) and not rel.lower().startswith("."):
                                out = dest_dir / f"zip_{img_idx}_{Path(rel).name}"
                                if not out.is_file():
                                    try:
                                        data = zf.read(n)
                                        if len(data) > 1024:
                                            out.write_bytes(data)
                                    except Exception:
                                        continue
                                if out.is_file():
                                    previews.append((Path(rel).name, out))
                                    img_idx += 1
            except Exception:
                pass

    if not previews:
        for img in sorted(dest_dir.iterdir()):
            if img.suffix.lower() in _IMAGE_EXTS and img.stat().st_size > 512:
                previews.append((img.name, img))

    return {
        "repo": repo,
        "branch": default_branch,
        "previews": previews,
        "yuck_files": yuck_files[:20],
        "used_fallback": used_fallback,
    }


def _fetch_repo_file_bytes(repo: str, yf: dict[str, Any], rel_path: str) -> bytes:
    zip_path = yf.get("zip_path")
    if zip_path and Path(zip_path).is_file():
        prefix = str(yf.get("zip_prefix", ""))
        with zipfile.ZipFile(zip_path, "r") as zf:
            return zf.read(prefix + rel_path)
    branch = str(yf.get("branch") or "main")
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{urllib.parse.quote(rel_path)}"
    return _http_bytes(url, timeout=10.0, max_bytes=2 * 1024 * 1024)


def _materialize_github_yuck(repo: str, yf: dict[str, Any], dst: Path, widget_id: str, folder_name: str) -> bool:
    dst.mkdir(parents=True, exist_ok=True)
    yuck_rel = str(yf["path"])
    scss_rel = yf.get("scss")
    scripts = yf.get("scripts") or []
    yuck_parent = Path(yuck_rel).parent

    (dst / "eww.yuck").write_bytes(_fetch_repo_file_bytes(repo, yf, yuck_rel))
    css_name: str | None = None
    if scss_rel:
        try:
            css_ext = ".css" if str(scss_rel).lower().endswith(".css") else ".scss"
            (dst / f"eww{css_ext}").write_bytes(_fetch_repo_file_bytes(repo, yf, str(scss_rel)))
            css_name = f"eww{css_ext}"
        except Exception:
            pass

    for sc_rel in scripts[:10]:
        try:
            rel_to_yuck = Path(sc_rel).relative_to(yuck_parent)
        except ValueError:
            rel_to_yuck = Path(Path(sc_rel).name)
        if ".." in rel_to_yuck.parts:
            continue
        sc_dst = dst / rel_to_yuck
        sc_dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            sc_dst.write_bytes(_fetch_repo_file_bytes(repo, yf, str(sc_rel)))
            sc_dst.chmod(0o755)
        except Exception:
            continue

    sub_label = Path(yuck_rel).parent.name or Path(yuck_rel).stem
    manifest = {
        "id": widget_id,
        "name": f"{sub_label} ({folder_name})",
        "author": repo.split("/")[0],
        "collection": folder_name,
        "version": "1.0.0",
        "format": "eww_yuck",
        "yuck": "eww.yuck",
        "custom_chrome": bool(css_name),
        "description": f"Importado desde github.com/{repo} ({yuck_rel}).",
        "default_span": [6, 3],
        "min_span": [4, 2],
        "max_span": [14, 6],
    }
    if css_name:
        manifest["css"] = css_name
    (dst / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True


def stage_github_widget_preview(repo: str, yf: dict[str, Any]) -> Path | None:
    """Download a single remote GitHub `.yuck` widget into preview cache for live rendering."""
    repo_slug = re.sub(r"[^a-z0-9]+", "-", repo.lower()).strip("-") or "repo"
    file_slug = re.sub(r"[^a-z0-9]+", "-", str(yf.get("path", "eww")).lower()).strip("-")[:36].strip("-")
    dst = PREVIEW_STAGE / "github" / repo_slug / file_slug
    try:
        _materialize_github_yuck(repo, yf, dst, file_slug or "preview", repo.split("/")[-1])
        return dst
    except Exception:
        return None


def install_github_widgets(repo: str, yuck_files: list[dict[str, Any]]) -> tuple[int, str, list[str]]:
    """Download and install one or more `.yuck` widgets from a GitHub repo into `~/.local/share/turing/widgets/`."""
    folder_slug = re.sub(r"[^a-z0-9]+", "-", repo.split("/")[-1].lower()).strip("-") or "eww-repo"
    folder_name = repo.split("/")[-1]
    folder_dir = WIDGETS_DIR / folder_slug
    folder_dir.mkdir(parents=True, exist_ok=True)
    installed_ids: list[str] = []

    for idx, yf in enumerate(yuck_files[:15], start=1):
        yuck_rel = str(yf["path"])
        sub_label = Path(yuck_rel).parent.name or Path(yuck_rel).stem
        sub_slug = re.sub(r"[^a-z0-9]+", "-", f"{folder_slug}-{sub_label}-{idx}".lower()).strip("-")[:38].strip("-")
        if not is_valid_pack_id(sub_slug):
            sub_slug = f"eww-{idx}"
        dst = folder_dir / sub_slug
        try:
            if _materialize_github_yuck(repo, yf, dst, sub_slug, folder_name):
                installed_ids.append(sub_slug)
        except Exception:
            continue

    notify_rust_widgets("reload")
    if not installed_ids:
        return (0, "No se pudo descargar ningún archivo .yuck del repositorio.", [])
    return (len(installed_ids), f"Carpeta «{folder_name}» instalada ({len(installed_ids)} widgets).", installed_ids)
