"""Wallpaper, Material You Color Source (Auto mpvpaper-daemon / Manual Palette) & Style module."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.runner import (
    AGS_CONFIG_DIR,
    AGS_STATE_DIR,
    MPVPAPER_CONFIG_DIR,
    ags_eval,
    build_clean_env,
    run_bg_async,
    run_cmd,
    run_cmd_async,
)
from ..core.theme_manager import (
    VISUAL_STYLE_JSON_PATH,
    ThemeManager,
    parse_material_scss,
    parse_visual_style_state,
)
from ..core.theme_packs import get_theme_pack, is_valid_pack_id, list_installed_packs
from ..core.widgets import (
    ComingSoonRow,
    FixedCoverPicture,
    GuardedSwitchRow,
    InlineColorPickerButton,
    SliderRow,
    SwatchChip,
)

COLORMODE_FILE = AGS_STATE_DIR / "user" / "colormode.txt"
COLOR_FILE = AGS_STATE_DIR / "user" / "color.txt"
COLORBACKEND_FILE = AGS_STATE_DIR / "user" / "colorbackend.txt"
COLOR_SOURCE_FILE = AGS_STATE_DIR / "user" / "saturno_color_source.json"

MPVPAPER_STATE_FILE = MPVPAPER_CONFIG_DIR / "state.json"
MPVPAPER_CONFIG_FILE = MPVPAPER_CONFIG_DIR / "config.json"

SWITCHCOLOR_SH = AGS_CONFIG_DIR / "scripts" / "color_generation" / "switchcolor.sh"
COLORGEN_SH = AGS_CONFIG_DIR / "scripts" / "color_generation" / "colorgen.sh"
WALLSET_SH = AGS_CONFIG_DIR / "scripts" / "rings" / "wallset"

SCHEME_OPTIONS = [
    ("tonalspot", "Tonal Spot (Android clásico)"),
    ("vibrant", "Vibrant (Vibrante)"),
    ("morevibrant", "Vibrant+ (Intenso)"),
    ("expressive", "Expressive (Expresivo)"),
    ("fidelity", "Fidelity (Fiel al tono)"),
    ("fruitsalad", "Fruit Salad (Multicolor)"),
    ("rainbow", "Rainbow (Arcoíris)"),
    ("neutral", "Neutral (Sobrio)"),
    ("monochrome", "Monochrome (Monocromo)"),
]

BACKENDS = [
    ("material", "Material You (Tonal)"),
    ("pywal", "Pywal (Clásico)"),
]

VISUAL_STYLE_OPTIONS = [
    ("default", "Turing Clásico (Material You / Glass)"),
    ("sekaipop", "SekaiPop (Keycap Pop UI)"),
]


def get_visual_style_options() -> list[tuple[str, str]]:
    """Return built-in visual styles plus every installed community theme pack."""
    opts = list(VISUAL_STYLE_OPTIONS)
    for pack in list_installed_packs():
        suffix = " · Animado" if pack.has_animations else ""
        opts.append((pack.id, f"{pack.name} ({pack.author}){suffix}"))
    return opts

WALLPAPERS_DIR = Path.home() / "Wallpapers"

DEFAULT_WALLPAPER_CATALOG: list[tuple[str, str]] = [
    ("turing-glass-jade.jpg", "Glass Jade"),
    ("turing-glass-ice.jpg", "Glass Ice"),
    ("turing-glass-amber.jpg", "Glass Amber"),
    ("turing-glass-violet.jpg", "Glass Violet"),
    ("turing-glass-rose.jpg", "Glass Rose"),
]


def _get_wall_thumb_path(src: Path, width: int = 320, height: int = 180) -> Path:
    """Return a cached low-res center-cropped JPEG thumbnail (cover fit) for instant rendering."""
    cache_dir = Path.home() / ".cache" / "turing" / "wall-thumbs"
    thumb = cache_dir / f"{src.stem}_{width}x{height}.jpg"
    try:
        if thumb.exists() and thumb.stat().st_mtime >= src.stat().st_mtime:
            return thumb
        from PIL import Image, ImageOps
        cache_dir.mkdir(parents=True, exist_ok=True)
        with Image.open(src) as im:
            rgb = im.convert("RGB")
            fitted = ImageOps.fit(
                rgb,
                (width, height),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
            fitted.save(thumb, "JPEG", quality=84, optimize=True)
        return thumb
    except Exception:
        return src


SEKAIPOP_UNIT_PRESETS = [
    ("auto", "Dinámica (fondo actual)", ""),
    ("vs", "Virtual Singer · Miku Teal", "#33CCBB"),
    ("ln", "Leo/need · Starlight Blue", "#4455DD"),
    ("mmj", "MORE MORE JUMP! · Clover Mint", "#66CC44"),
    ("vbs", "Vivid BAD SQUAD · Street Magenta", "#EE1166"),
    ("wxs", "Wonderlands×Showtime · Pop Orange", "#FF9900"),
    ("n25", "Nightcord at 25:00 · Midnight Violet", "#884499"),
    ("mono", "Monochrome Pop · Graphite Ink", "#3A3D4A"),
]


def read_visual_style() -> tuple[str, str]:
    """Return (style, unit) from visual_style.json."""
    st = parse_visual_style_state(VISUAL_STYLE_JSON_PATH)
    style = str(st.get("style", "default") or "default").strip().lower()
    if style not in ("default", "sekaipop"):
        style = "default"
    unit = str(st.get("unit", "auto") or "auto").strip().lower()
    valid_units = {u[0] for u in SEKAIPOP_UNIT_PRESETS}
    if unit not in valid_units:
        unit = "auto"
    return style, unit


def write_visual_style(style: str, unit: str = "auto") -> None:
    VISUAL_STYLE_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    clean = str(style or "default").strip().lower()
    if clean not in ("default", "sekaipop") and not (is_valid_pack_id(clean) and get_theme_pack(clean) is not None):
        clean = "default"
    payload = {
        "style": clean,
        "unit": str(unit or "auto").strip().lower(),
    }
    VISUAL_STYLE_JSON_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def apply_hypr_visual_style(style: str) -> None:
    """Apply or revert Hyprland keycap borders and hard zero-blur drop shadows."""
    is_sekaipop = str(style).strip().lower() == "sekaipop"
    if is_sekaipop:
        batch = (
            "keyword general:border_size 3; "
            "keyword decoration:rounding 16; "
            "keyword decoration:shadow:enabled true; "
            "keyword decoration:shadow:range 1; "
            "keyword decoration:shadow:render_power 1; "
            "keyword decoration:shadow:offset 0 5; "
            "keyword decoration:shadow:color rgba(121218ee)"
        )
    else:
        batch = (
            "keyword general:border_size 2; "
            "keyword decoration:rounding 10; "
            "keyword decoration:shadow:enabled false"
        )
    run_cmd_async(["hyprctl", "--batch", batch], timeout=3.0)


def is_pywal_available() -> bool:
    """Return True only when `wal` binary is actually installed on the system or venv."""
    venv_wal = AGS_STATE_DIR / ".venv" / "bin" / "wal"
    if venv_wal.exists():
        return True
    return shutil.which("wal", path=build_clean_env().get("PATH")) is not None


def get_available_backends() -> list[tuple[str, str]]:
    """Return color backends that are actually runnable in this environment."""
    if is_pywal_available():
        return list(BACKENDS)
    return [b for b in BACKENDS if b[0] != "pywal"]

AUTO_MODES = [
    ("full", "Pantalla completa (full)"),
    ("window", "Cualquier ventana (window)"),
    ("off", "Nunca pausar (off)"),
]

WALLPAPER_TRANSITIONS = [
    ("gpu_fade", "Fundido GPU 60fps (Fade)"),
    ("grow", "Círculo expansivo 60fps (Grow)"),
    ("fade", "Fundido suave 60fps (Fade)"),
    ("wipe", "Barrido diagonal 60fps (Wipe)"),
    ("wave", "Onda fluida 60fps (Wave)"),
    ("outer", "Círculo entrante 60fps (Outer)"),
    ("left", "Deslizar izquierda 60fps (Left)"),
    ("right", "Deslizar derecha 60fps (Right)"),
    ("top", "Deslizar arriba 60fps (Top)"),
    ("bottom", "Deslizar abajo 60fps (Bottom)"),
    ("random", "Aleatoria 60fps (Random)"),
    ("none", "Sin animación (Instantáneo)"),
]

PALETTE_PRESETS = [
    ("Azul Pixel", "#4285F4"),
    ("Lavanda", "#7C5CFF"),
    ("Esmeralda", "#00A878"),
    ("Ámbar Saturno", "#D9822B"),
    ("Rubí", "#D9465F"),
    ("Cian Orbital", "#0097B2"),
    ("Rosa Coral", "#E05A97"),
    ("Grafito", "#606B7D"),
]


def read_colormode() -> tuple[str, str, str]:
    """Read (lightdark, transparency, scheme) from colormode.txt."""
    mode, transp, scheme = "dark", "transparent", "vibrant"
    if COLORMODE_FILE.exists():
        lines = COLORMODE_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
        if len(lines) >= 1 and lines[0].strip():
            mode = lines[0].strip()
        if len(lines) >= 2 and lines[1].strip():
            transp = lines[1].strip()
        if len(lines) >= 3 and lines[2].strip():
            scheme = lines[2].strip()
    return mode, transp, scheme


def write_colormode(mode: str, transp: str, scheme: str) -> None:
    COLORMODE_FILE.parent.mkdir(parents=True, exist_ok=True)
    COLORMODE_FILE.write_text(f"{mode}\n{transp}\n{scheme}\n", encoding="utf-8")


def read_color_hex() -> str:
    if COLOR_FILE.exists():
        val = COLOR_FILE.read_text(encoding="utf-8", errors="ignore").strip().splitlines()
        if val and val[0].startswith("#"):
            return val[0].strip()
    return "#4285F4"


def write_color_hex(hex_color: str) -> None:
    COLOR_FILE.parent.mkdir(parents=True, exist_ok=True)
    COLOR_FILE.write_text(f"{hex_color.strip()}\n", encoding="utf-8")


def read_mpvpaper_state() -> dict:
    if not MPVPAPER_STATE_FILE.exists():
        return {}
    try:
        return json.loads(MPVPAPER_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def resolve_mpvpaper_image_path(state: dict | None = None) -> str | None:
    """Return best image path (thumbnail first, then effective/original) from mpvpaper-daemon."""
    st = state if state is not None else read_mpvpaper_state()
    for key in ("thumbnail_path", "effective_path", "original_path"):
        candidate = st.get(key)
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def read_mpvpaper_config() -> dict:
    default = {
        "max_width": 1920,
        "max_height": 1080,
        "auto_pause": True,
        "auto_mode": "full",
        "ffmpeg_crf": 20,
        "notifications": True,
        "enable_colorgen": True,
        "static_backend": "swaybg",
        "transition_type": "gpu_fade",
        "transition_duration": 0.65,
        "transition_from_cursor": True,
    }
    if not MPVPAPER_CONFIG_FILE.exists():
        return default
    try:
        data = json.loads(MPVPAPER_CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            default.update(data)
    except Exception:
        pass
    return default


def write_mpvpaper_config(patch: dict) -> dict:
    cfg = read_mpvpaper_config()
    cfg.update(patch)
    MPVPAPER_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    MPVPAPER_CONFIG_FILE.write_text(json.dumps(cfg, indent=4) + "\n", encoding="utf-8")
    return cfg


def read_color_source_mode(mpv_cfg: dict | None = None) -> str:
    """Return 'auto_wallpaper' or 'manual_palette'."""
    if COLOR_SOURCE_FILE.exists():
        try:
            data = json.loads(COLOR_SOURCE_FILE.read_text(encoding="utf-8"))
            mode = data.get("mode")
            if mode in ("auto_wallpaper", "manual_palette"):
                return mode
        except Exception:
            pass
    cfg = mpv_cfg if mpv_cfg is not None else read_mpvpaper_config()
    return "auto_wallpaper" if cfg.get("enable_colorgen", True) else "manual_palette"


def write_color_source_mode(mode: str, selected_hex: str | None = None) -> None:
    COLOR_SOURCE_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {"mode": mode}
    if selected_hex:
        payload["manual_hex"] = selected_hex
    COLOR_SOURCE_FILE.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


class ColorThemeModule(SettingsModule):
    meta = ModuleMeta(
        id="color_theme",
        title="Fondo y estilo",
        subtitle_default="Fondo de pantalla, paleta Material You y modo oscuro",
        icon_name="preferences-desktop-wallpaper-symbolic",
        badge_style="primary",
        aliases=("color", "colors", "theme", "style", "wallpaper", "material", "colores", "fondo", "sekaipop", "keycap"),
        section="escritorio",
        order=10,
    )

    def __init__(self, theme_manager: ThemeManager | None = None) -> None:
        super().__init__()
        self._theme_manager = theme_manager
        self._source_mode: str = "auto_wallpaper"
        self._scheme_id: str = "vibrant"
        self._visual_style: str = "default"
        self._sekaipop_unit: str = "auto"
        self._updating: bool = False

        # UI refs
        self._wall_picture: FixedCoverPicture | None = None
        self._last_wall_thumb_path: str | None = None
        self._wall_title_lbl: Gtk.Label | None = None
        self._wall_meta_lbl: Gtk.Label | None = None
        self._swatches: dict[str, SwatchChip] = {}

        self._visual_style_combo: Adw.ComboRow | None = None
        self._sekaipop_unit_combo: Adw.ComboRow | None = None

        self._source_combo: Adw.ComboRow | None = None
        self._extract_wall_row: Adw.ActionRow | None = None
        self._palette_group: Adw.PreferencesGroup | None = None
        self._preset_buttons: dict[str, Gtk.Button] = {}
        self._wall_gallery_buttons: dict[str, Gtk.Button] = {}
        self._color_btn: InlineColorPickerButton | None = None

        self._dark_switch: GuardedSwitchRow | None = None
        self._transp_switch: GuardedSwitchRow | None = None
        self._scheme_combo: Adw.ComboRow | None = None
        self._backend_combo: Adw.ComboRow | None = None

        self._mpv_autopause: GuardedSwitchRow | None = None
        self._mpv_automode: Adw.ComboRow | None = None
        self._mpv_notif: GuardedSwitchRow | None = None
        self._mpv_colorgen: GuardedSwitchRow | None = None
        self._mpv_crf: SliderRow | None = None
        self._wall_trans_combo: Adw.ComboRow | None = None
        self._wall_trans_dur: SliderRow | None = None
        self._wall_trans_cursor: GuardedSwitchRow | None = None

        if self._theme_manager is not None:
            self._theme_manager.on_theme_changed(lambda _tm: self._refresh_swatches())

    def get_live_summary(self) -> str:
        mode_lbl = "Auto (fondo)" if self._source_mode == "auto_wallpaper" else "Paleta manual"
        dark_lbl = "Oscuro" if read_colormode()[0] == "dark" else "Claro"
        style_tag = " · SekaiPop" if self._visual_style == "sekaipop" else ""
        return f"{mode_lbl} · {dark_lbl} · {self._scheme_id}{style_tag}"

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(self.meta.id, "Estilo visual (Turing / SekaiPop)", "Activar modo visual SekaiPop Keycap UI y paletas de unidad", ("sekaipop", "sekai", "keycap", "pop", "estilo visual", "visual"), "applications-graphics-symbolic"),
            SearchEntry(self.meta.id, "Origen de colores (Automático / Paleta manual)", "Usar fondo de mpvpaper-daemon o elegir paleta de color", ("paleta", "automatico", "mpvpaper", "colorgen", "tema"), "color-select-symbolic"),
            SearchEntry(self.meta.id, "Fondo de pantalla", "Imagen o video en mpvpaper-daemon", ("wallpaper", "fondo", "video", "wallset"), "preferences-desktop-wallpaper-symbolic"),
            SearchEntry(self.meta.id, "Tema oscuro y transparencia", "Modo oscuro Material You y transparencia del shell", ("oscuro", "dark", "claro", "transparencia"), "weather-clear-night-symbolic"),
            SearchEntry(self.meta.id, "Esquema Material You", "Vibrant, Tonal Spot, Fidelity, Monochrome...", ("vibrant", "tonal", "esquema", "scheme"), "applications-graphics-symbolic"),
            SearchEntry(self.meta.id, "Horario claro/oscuro automático", "Cambio según hora del día (Próximamente)", ("horario", "automatico", "noche"), "preferences-system-time-symbolic", True),
            SearchEntry(self.meta.id, "Paquetes de iconos y cursores", "Temas GTK e iconos del sistema (Próximamente)", ("iconos", "cursores", "fuentes"), "preferences-desktop-appearance-symbolic", True),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        # 1. Hero Wallpaper Preview Card + Palette Strip (Android Wallpaper & Style)
        hero_group = Adw.PreferencesGroup(title="Fondo actual (mpvpaper-daemon)")
        hero_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        hero_box.add_css_class("saturno-hero-card")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self._last_wall_thumb_path = None
        self._wall_picture = FixedCoverPicture(156, 88, "wallpaper-preview-frame")

        wall_info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
        wall_info_box.set_hexpand(True)
        self._wall_title_lbl = Gtk.Label(label="Sin fondo registrado", xalign=0)
        self._wall_title_lbl.add_css_class("heading")
        self._wall_title_lbl.set_ellipsize(3)  # END
        self._wall_meta_lbl = Gtk.Label(label="mpvpaper-daemon", xalign=0)
        self._wall_meta_lbl.add_css_class("dim-label")
        self._wall_meta_lbl.add_css_class("caption")

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pick_wall_btn = Gtk.Button(label="Cambiar fondo")
        pick_wall_btn.add_css_class("suggested-action")
        pick_wall_btn.add_css_class("pill")
        pick_wall_btn.connect("clicked", lambda *_: self._pick_wallpaper_file())

        rand_wall_btn = Gtk.Button(icon_name="media-playlist-shuffle-symbolic", tooltip_text="Fondo aleatorio (wallset random)")
        rand_wall_btn.add_css_class("circular")
        rand_wall_btn.connect("clicked", lambda *_: self._run_wallpaper_cmd([str(WALLSET_SH), "random"]))

        btn_bar.append(pick_wall_btn)
        btn_bar.append(rand_wall_btn)

        wall_info_box.append(self._wall_title_lbl)
        wall_info_box.append(self._wall_meta_lbl)
        wall_info_box.append(btn_bar)

        top_row.append(self._wall_picture)
        top_row.append(wall_info_box)
        hero_box.append(top_row)

        # Live Material You tokens strip
        swatch_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, halign=Gtk.Align.CENTER)
        swatch_box.set_margin_top(4)
        for token_key, label in (
            ("primary", "Primario"),
            ("secondary", "Secund."),
            ("tertiary", "Terciario"),
            ("primaryContainer", "Conten."),
            ("surfaceContainerHigh", "Tarjeta"),
            ("error", "Error"),
        ):
            chip = SwatchChip(label, "#424754")
            self._swatches[token_key] = chip
            swatch_box.append(chip)
        hero_box.append(swatch_box)

        hero_group.add(hero_box)
        self._wall_trans_combo = Adw.ComboRow(
            title="Animación de fondo",
            model=Gtk.StringList.new([lbl for _, lbl in WALLPAPER_TRANSITIONS]),
        )
        self._wall_trans_combo.connect("notify::selected", self._on_wall_trans_changed)
        hero_group.add(self._wall_trans_combo)
        page.add(hero_group)

        # 1.25 Default Turing OS Wallpapers Gallery
        wall_gallery_group = Adw.PreferencesGroup(
            title="Fondos predeterminados de Turing OS",
            description="Selecciona un fondo incluido para aplicarlo al instante con su paleta Material You",
        )
        wall_gallery_box = self._build_wallpaper_gallery(compact=False)
        if wall_gallery_box is not None:
            wall_gallery_group.add(wall_gallery_box)
            page.add(wall_gallery_group)

        # 1.5 Visual Style Mode (Turing Clásico vs SekaiPop Keycap UI)
        visual_group = Adw.PreferencesGroup(
            title="Estilo visual del entorno",
            description="Cambia entre el estilo clásico de Turing OS y el modo visual SekaiPop Keycap",
        )
        self._visual_style_options = get_visual_style_options()
        self._visual_style_combo = Adw.ComboRow(
            title="Estilo visual",
            subtitle="Contornos tinta, relieve interior y sombras pop en barras, menús y ventanas",
            model=Gtk.StringList.new([lbl for _, lbl in self._visual_style_options]),
        )
        self._visual_style_combo.add_prefix(Gtk.Image.new_from_icon_name("applications-graphics-symbolic"))
        self._visual_style_combo.connect("notify::selected", self._on_visual_style_changed)
        visual_group.add(self._visual_style_combo)

        self._sekaipop_unit_combo = Adw.ComboRow(
            title="Paleta de unidad SekaiPop",
            subtitle="Colores característicos inspirados en Project Sekai o dinámico del fondo",
            model=Gtk.StringList.new([lbl for _, lbl, _ in SEKAIPOP_UNIT_PRESETS]),
        )
        self._sekaipop_unit_combo.add_prefix(Gtk.Image.new_from_icon_name("color-select-symbolic"))
        self._sekaipop_unit_combo.connect("notify::selected", self._on_sekaipop_unit_changed)
        visual_group.add(self._sekaipop_unit_combo)
        page.add(visual_group)

        # 2. Color Source Mode (Auto from mpvpaper-daemon vs Manual Palette)
        source_group = Adw.PreferencesGroup(
            title="Origen de colores Material You",
            description="Elige extracción automática del fondo de mpvpaper-daemon o una paleta manual",
        )

        source_model = Gtk.StringList.new([
            "Automática (Fondo actual de mpvpaper-daemon)",
            "Paleta de color manual",
        ])
        self._source_combo = Adw.ComboRow(
            title="Modo de paleta",
            subtitle="Sincronizado con mpvpaper-daemon",
            model=source_model,
        )
        self._source_combo.add_prefix(Gtk.Image.new_from_icon_name("color-select-symbolic"))
        self._source_combo.connect("notify::selected", self._on_source_mode_changed)
        source_group.add(self._source_combo)

        self._extract_wall_row = Adw.ActionRow(
            title="Extraer paleta del fondo actual",
            subtitle="Recalcula Material You usando la miniatura activa de mpvpaper-daemon",
        )
        self._extract_wall_row.add_prefix(Gtk.Image.new_from_icon_name("view-refresh-symbolic"))
        reextract_btn = Gtk.Button(label="Aplicar del fondo", valign=Gtk.Align.CENTER)
        reextract_btn.add_css_class("pill")
        reextract_btn.connect("clicked", lambda *_: self._apply_auto_from_wallpaper())
        self._extract_wall_row.add_suffix(reextract_btn)
        source_group.add(self._extract_wall_row)
        page.add(source_group)

        # 3. Manual Palette Picker Group
        self._palette_group = Adw.PreferencesGroup(
            title="Paleta de color manual",
            description="Selecciona un color base estilo Android o toma uno de la pantalla",
        )

        presets_row = Adw.ActionRow(
            title="Colores recomendados",
            subtitle="Toca un color para activar la paleta manual",
        )
        presets_flow = self._build_preset_flow(max_per_line=8)
        presets_row.add_suffix(presets_flow)
        self._palette_group.add(presets_row)

        custom_color_row = Adw.ActionRow(
            title="Color personalizado",
            subtitle="Selector de color integrado sin ventanas externas",
        )
        custom_color_row.add_prefix(Gtk.Image.new_from_icon_name("applications-graphics-symbolic"))

        self._color_btn = InlineColorPickerButton(
            read_color_hex(),
            title="Color personalizado",
            subtitle="Elige un tono base para generar tu paleta Material You",
            on_change=self._on_custom_color_picked,
        )

        custom_color_row.add_suffix(self._color_btn)
        self._palette_group.add(custom_color_row)
        page.add(self._palette_group)

        # 4. Material You Style Options
        style_group = Adw.PreferencesGroup(title="Estilo Material You")
        self._dark_switch = GuardedSwitchRow(
            title="Tema oscuro",
            subtitle="Alternar entre interfaz oscura y clara",
            icon_name="weather-clear-night-symbolic",
            active=True,
            on_toggle=self._on_dark_toggled,
        )
        self._transp_switch = GuardedSwitchRow(
            title="Transparencia del entorno",
            subtitle="Aplica superficies translúcidas en barras, AGS y Ajustes",
            icon_name="applications-graphics-symbolic",
            active=True,
            on_toggle=self._on_transp_toggled,
        )
        scheme_model = Gtk.StringList.new([lbl for _, lbl in SCHEME_OPTIONS])
        self._scheme_combo = Adw.ComboRow(
            title="Esquema de generación",
            subtitle="Algoritmo de armonía Material You",
            model=scheme_model,
        )
        self._scheme_combo.add_prefix(Gtk.Image.new_from_icon_name("applications-graphics-symbolic"))
        self._scheme_combo.connect("notify::selected", self._on_scheme_changed)

        self._available_backends = get_available_backends()
        backend_model = Gtk.StringList.new([lbl for _, lbl in self._available_backends])
        self._backend_combo = Adw.ComboRow(
            title="Motor de paleta",
            subtitle="Generador usado al extraer colores de imágenes",
            model=backend_model,
        )
        self._backend_combo.add_prefix(Gtk.Image.new_from_icon_name("utilities-terminal-symbolic"))
        self._backend_combo.connect("notify::selected", self._on_backend_changed)

        style_group.add(self._dark_switch)
        style_group.add(self._transp_switch)
        style_group.add(self._scheme_combo)
        style_group.add(self._backend_combo)
        if not is_pywal_available():
            style_group.add(
                ComingSoonRow(
                    "Motor Pywal (clásico)",
                    "Requiere instalar pywal (wal) para habilitar este backend",
                    "utilities-terminal-symbolic",
                )
            )
        page.add(style_group)

        # 5. mpvpaper-daemon settings
        mpv_group = Adw.PreferencesGroup(
            title="Motor de fondos (mpvpaper-daemon)",
            description="Control de reproducción de video/imagen y optimización",
        )
        self._mpv_colorgen = GuardedSwitchRow(
            title="Colorgen automático al cambiar fondo",
            subtitle="Extrae colores automáticamente cuando cambia el wallpaper",
            icon_name="view-refresh-symbolic",
            active=True,
            on_toggle=self._on_mpv_colorgen_toggled,
        )
        self._mpv_autopause = GuardedSwitchRow(
            title="Pausar fondo animado al cubrir pantalla",
            subtitle="Ahorra GPU/batería cuando hay ventanas maximizadas",
            icon_name="media-playback-pause-symbolic",
            active=True,
            on_toggle=lambda on: write_mpvpaper_config({"auto_pause": on}),
        )
        automode_model = Gtk.StringList.new([lbl for _, lbl in AUTO_MODES])
        self._mpv_automode = Adw.ComboRow(
            title="Condición de auto-pausa",
            model=automode_model,
        )
        self._mpv_automode.connect("notify::selected", self._on_mpv_automode_changed)
        self._mpv_notif = GuardedSwitchRow(
            title="Notificaciones de mpvpaper-daemon",
            subtitle="Avisar al optimizar o cambiar fondo",
            icon_name="preferences-system-notifications-symbolic",
            active=True,
            on_toggle=lambda on: write_mpvpaper_config({"notifications": on}),
        )
        self._mpv_crf = SliderRow(
            title="Calidad de reescalado FFmpeg (CRF)",
            subtitle="Menor valor = mayor calidad de video (14–30)",
            icon_name="video-x-generic-symbolic",
            min_val=14,
            max_val=30,
            step=1,
            value=20,
            on_change=lambda v: write_mpvpaper_config({"ffmpeg_crf": int(round(v))}),
            debounce_ms=150,
        )
        self._wall_trans_combo = Adw.ComboRow(
            title="Animación al cambiar fondo",
            subtitle="GPU fluido con Hyprland o efectos avanzados vía awww",
            model=Gtk.StringList.new([lbl for _, lbl in WALLPAPER_TRANSITIONS]),
        )
        self._wall_trans_combo.add_prefix(Gtk.Image.new_from_icon_name("preferences-desktop-wallpaper-symbolic"))
        self._wall_trans_combo.connect("notify::selected", self._on_wall_trans_changed)

        self._wall_trans_dur = SliderRow(
            title="Duración de animación",
            subtitle="Velocidad de la transición entre fondos",
            icon_name="preferences-system-time-symbolic",
            min_val=0.2,
            max_val=2.5,
            step=0.1,
            value=0.9,
            unit=" s",
            on_change=lambda v: write_mpvpaper_config({"transition_duration": round(float(v), 1)}),
            debounce_ms=120,
        )
        self._wall_trans_cursor = GuardedSwitchRow(
            title="Origen desde el cursor",
            subtitle="Expande el círculo desde la posición del puntero (Grow / Outer)",
            icon_name="input-mouse-symbolic",
            active=True,
            on_toggle=lambda on: write_mpvpaper_config({"transition_from_cursor": bool(on)}),
        )

        mpv_group.add(self._wall_trans_combo)
        mpv_group.add(self._wall_trans_dur)
        mpv_group.add(self._wall_trans_cursor)
        mpv_group.add(self._mpv_colorgen)
        mpv_group.add(self._mpv_autopause)
        mpv_group.add(self._mpv_automode)
        mpv_group.add(self._mpv_notif)
        mpv_group.add(self._mpv_crf)
        page.add(mpv_group)

        # 6. Próximamente
        future_group = Adw.PreferencesGroup(title="Más opciones de estilo")
        future_group.add(ComingSoonRow("Horario claro / oscuro automático", "Cambiar tema según atardecer y amanecer", "preferences-system-time-symbolic"))
        future_group.add(ComingSoonRow("Paquetes de iconos y cursores", "Selector unificado de iconos GTK/Qt y cursor", "preferences-desktop-appearance-symbolic"))
        future_group.add(ComingSoonRow("Tipografía del sistema", "Fuentes de interfaz, reloj y monospace", "preferences-desktop-font-symbolic"))
        future_group.add(ComingSoonRow("Editor de plantillas Matugen", "Personalizar tokens para Fuzzel, Kitty y Qt", "document-edit-symbolic"))
        page.add(future_group)

        self.refresh()
        return page

    def build_compact_page(self) -> Adw.PreferencesPage:
        """Compact view for Notification & Control Center: Wallpaper + Color Palette."""
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        # 1. Compact Wallpaper Hero Card
        hero_group = Adw.PreferencesGroup(title="Fondo de pantalla")
        hero_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        hero_box.add_css_class("saturno-hero-card")

        self._last_wall_thumb_path = None
        self._wall_picture = FixedCoverPicture(96, 54, "wallpaper-preview-frame")

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
        info_box.set_hexpand(True)
        self._wall_title_lbl = Gtk.Label(label="Sin fondo registrado", xalign=0)
        self._wall_title_lbl.add_css_class("heading")
        self._wall_title_lbl.set_ellipsize(3)
        self._wall_meta_lbl = Gtk.Label(label="mpvpaper-daemon", xalign=0)
        self._wall_meta_lbl.add_css_class("dim-label")
        self._wall_meta_lbl.add_css_class("caption")
        self._wall_meta_lbl.set_ellipsize(3)

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        pick_btn = Gtk.Button(label="Cambiar")
        pick_btn.add_css_class("suggested-action")
        pick_btn.add_css_class("pill")
        pick_btn.connect("clicked", lambda *_: self._pick_wallpaper_file())

        rand_btn = Gtk.Button(icon_name="media-playlist-shuffle-symbolic", tooltip_text="Fondo aleatorio")
        rand_btn.add_css_class("circular")
        rand_btn.connect("clicked", lambda *_: self._run_wallpaper_cmd([str(WALLSET_SH), "random"]))
        btn_bar.append(pick_btn)
        btn_bar.append(rand_btn)

        info_box.append(self._wall_title_lbl)
        info_box.append(self._wall_meta_lbl)
        info_box.append(btn_bar)
        hero_box.append(self._wall_picture)
        hero_box.append(info_box)
        hero_group.add(hero_box)
        self._wall_trans_combo = Adw.ComboRow(
            title="Animación de fondo",
            model=Gtk.StringList.new([lbl for _, lbl in WALLPAPER_TRANSITIONS]),
        )
        self._wall_trans_combo.connect("notify::selected", self._on_wall_trans_changed)
        hero_group.add(self._wall_trans_combo)
        wall_gallery_compact = self._build_wallpaper_gallery(compact=True)
        if wall_gallery_compact is not None:
            hero_group.add(wall_gallery_compact)
        page.add(hero_group)

        # 2. Compact Palette & Style Controls
        self._palette_group = Adw.PreferencesGroup(title="Paleta y estilo Material You")

        self._visual_style_options = get_visual_style_options()
        self._visual_style_combo = Adw.ComboRow(
            title="Estilo visual",
            model=Gtk.StringList.new([lbl for _, lbl in self._visual_style_options]),
        )
        self._visual_style_combo.add_prefix(Gtk.Image.new_from_icon_name("applications-graphics-symbolic"))
        self._visual_style_combo.connect("notify::selected", self._on_visual_style_changed)
        self._palette_group.add(self._visual_style_combo)

        self._sekaipop_unit_combo = Adw.ComboRow(
            title="Paleta SekaiPop",
            model=Gtk.StringList.new([lbl for _, lbl, _ in SEKAIPOP_UNIT_PRESETS]),
        )
        self._sekaipop_unit_combo.add_prefix(Gtk.Image.new_from_icon_name("color-select-symbolic"))
        self._sekaipop_unit_combo.connect("notify::selected", self._on_sekaipop_unit_changed)
        self._palette_group.add(self._sekaipop_unit_combo)

        source_model = Gtk.StringList.new([
            "Automática (Fondo)",
            "Paleta manual",
        ])
        self._source_combo = Adw.ComboRow(title="Origen de colores", model=source_model)
        self._source_combo.add_prefix(Gtk.Image.new_from_icon_name("color-select-symbolic"))
        self._source_combo.connect("notify::selected", self._on_source_mode_changed)
        self._palette_group.add(self._source_combo)

        presets_row = Adw.ActionRow(title="Colores rápidos")
        presets_flow = self._build_preset_flow(max_per_line=4)
        presets_row.add_suffix(presets_flow)
        self._palette_group.add(presets_row)

        custom_row = Adw.ActionRow(title="Color personalizado")
        self._color_btn = InlineColorPickerButton(
            read_color_hex(),
            title="Color personalizado",
            subtitle="Elige un tono base para Material You",
            on_change=self._on_custom_color_picked,
        )
        custom_row.add_suffix(self._color_btn)
        self._palette_group.add(custom_row)

        self._scheme_combo = Adw.ComboRow(
            title="Esquema",
            model=Gtk.StringList.new([lbl for _, lbl in SCHEME_OPTIONS]),
        )
        self._scheme_combo.connect("notify::selected", self._on_scheme_changed)
        self._palette_group.add(self._scheme_combo)

        self._dark_switch = GuardedSwitchRow(
            title="Tema oscuro",
            icon_name="weather-clear-night-symbolic",
            active=True,
            on_toggle=self._on_dark_toggled,
        )
        self._palette_group.add(self._dark_switch)

        page.add(self._palette_group)
        self.refresh()
        return page

    def _build_wallpaper_gallery(self, compact: bool = False) -> Gtk.Widget | None:
        self._wall_gallery_buttons.clear()
        items: list[tuple[Path, str]] = []
        for fname, title in DEFAULT_WALLPAPER_CATALOG:
            p = WALLPAPERS_DIR / fname
            if p.exists():
                items.append((p, title))
        if not items:
            return None

        flow = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            max_children_per_line=3,
            min_children_per_line=3,
            row_spacing=6 if compact else 10,
            column_spacing=6 if compact else 10,
            homogeneous=True,
        )
        flow.set_margin_top(6 if compact else 4)
        tw, th = (96, 54) if compact else (140, 80)
        for path, title in items:
            btn = Gtk.Button(tooltip_text=title)
            btn.add_css_class("wallpaper-gallery-card")
            btn.add_css_class("flat")
            btn.set_halign(Gtk.Align.CENTER)
            btn.set_valign(Gtk.Align.START)
            btn.set_hexpand(False)
            btn.set_vexpand(False)
            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3 if compact else 5)
            thumb = _get_wall_thumb_path(path, 320, 180)
            pic = FixedCoverPicture(tw, th, "wallpaper-gallery-thumb")
            pic.set_texture_file(thumb)
            vbox.append(pic)
            if not compact:
                lbl = Gtk.Label(label=title, xalign=0.5)
                lbl.add_css_class("caption")
                lbl.set_ellipsize(3)
                lbl.set_max_width_chars(16)
                vbox.append(lbl)
            btn.set_child(vbox)
            btn.connect("clicked", lambda _b, wp=str(path): self._run_wallpaper_cmd([str(WALLSET_SH), wp]))
            self._wall_gallery_buttons[str(path)] = btn
            flow.append(btn)
        return flow

    def _build_preset_flow(self, max_per_line: int = 8) -> Gtk.FlowBox:
        flow = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            max_children_per_line=max_per_line,
            min_children_per_line=4,
            row_spacing=6,
            column_spacing=6,
            valign=Gtk.Align.CENTER,
        )
        self._preset_buttons.clear()
        for name, hex_val in PALETTE_PRESETS:
            btn = Gtk.Button(tooltip_text=f"{name} ({hex_val})")
            btn.set_halign(Gtk.Align.CENTER)
            btn.set_valign(Gtk.Align.CENTER)
            btn.set_size_request(36 if max_per_line <= 4 else 40, 36 if max_per_line <= 4 else 40)
            btn.add_css_class("palette-preset-btn")
            dot = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            dot.set_size_request(24 if max_per_line <= 4 else 26, 24 if max_per_line <= 4 else 26)
            dot.add_css_class("palette-dot")
            prov = Gtk.CssProvider()
            prov.load_from_string(f".palette-dot {{ background-color: {hex_val}; }}")
            dot.get_style_context().add_provider(prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            btn.set_child(dot)
            btn.connect("clicked", lambda _b, h=hex_val: self._apply_manual_hex(h))
            self._preset_buttons[hex_val.upper()] = btn
            flow.append(btn)
        return flow

    def _refresh_swatches(self) -> None:
        tokens = parse_material_scss()
        for key, chip in self._swatches.items():
            if key in tokens:
                chip.set_color(tokens[key])

    def refresh(self) -> None:
        self._updating = True
        try:
            mode, transp, scheme = read_colormode()
            self._scheme_id = scheme
            self._visual_style, self._sekaipop_unit = read_visual_style()
            mpv_state = read_mpvpaper_state()
            mpv_cfg = read_mpvpaper_config()
            self._source_mode = read_color_source_mode(mpv_cfg)
            current_hex = read_color_hex()

            # Wallpaper preview (always load low-res cover-cropped thumbnail)
            thumb = resolve_mpvpaper_image_path(mpv_state)
            if self._wall_picture and thumb != self._last_wall_thumb_path:
                self._last_wall_thumb_path = thumb
                if thumb:
                    lowres = _get_wall_thumb_path(Path(thumb), 320, 180)
                    self._wall_picture.set_texture_file(lowres)
                else:
                    self._wall_picture.set_texture_file(None)

            if self._wall_title_lbl:
                orig = mpv_state.get("original_path") or ""
                self._wall_title_lbl.set_text(Path(orig).name if orig else "Sin fondo activo")
            active_orig = str(mpv_state.get("original_path") or "")
            for wp_str, wbtn in self._wall_gallery_buttons.items():
                if wp_str == active_orig:
                    wbtn.add_css_class("is-active")
                else:
                    wbtn.remove_css_class("is-active")
            if self._wall_meta_lbl:
                orig_res = mpv_state.get("original_resolution", "?")
                eff_res = mpv_state.get("effective_resolution", "?")
                self._wall_meta_lbl.set_text(f"{orig_res} → {eff_res} · mpvpaper-daemon")

            # Visual style selector (Turing Clásico, SekaiPop & installed community packs)
            if self._visual_style_combo:
                opts = get_visual_style_options()
                self._visual_style_options = opts
                self._visual_style_combo.set_model(Gtk.StringList.new([lbl for _, lbl in opts]))
                vs_idx = next(
                    (i for i, (val, _) in enumerate(opts) if val == self._visual_style),
                    0,
                )
                self._visual_style_combo.set_selected(vs_idx)
            if self._sekaipop_unit_combo:
                u_idx = next(
                    (i for i, (val, _, _) in enumerate(SEKAIPOP_UNIT_PRESETS) if val == self._sekaipop_unit),
                    0,
                )
                self._sekaipop_unit_combo.set_selected(u_idx)
                self._sekaipop_unit_combo.set_visible(self._visual_style == "sekaipop")

            # Color source selector
            if self._source_combo:
                self._source_combo.set_selected(0 if self._source_mode == "auto_wallpaper" else 1)
            self._sync_source_visibility()

            # Manual palette highlight & color button
            for hx, btn in self._preset_buttons.items():
                if hx == current_hex.upper() and self._source_mode == "manual_palette":
                    btn.add_css_class("is-active")
                else:
                    btn.remove_css_class("is-active")

            if self._color_btn:
                self._color_btn.set_hex_color_silent(current_hex)

            # Style switches & combos
            if self._dark_switch:
                self._dark_switch.set_active_silent(mode == "dark")
            if self._transp_switch:
                self._transp_switch.set_active_silent(transp == "transparent")
            if self._scheme_combo:
                idx = next((i for i, (val, _) in enumerate(SCHEME_OPTIONS) if val == scheme), 1)
                self._scheme_combo.set_selected(idx)

            backend = "material"
            if COLORBACKEND_FILE.exists():
                backend = COLORBACKEND_FILE.read_text(encoding="utf-8", errors="ignore").strip() or "material"
            if backend == "pywal" and not is_pywal_available():
                backend = "material"
                COLORBACKEND_FILE.parent.mkdir(parents=True, exist_ok=True)
                COLORBACKEND_FILE.write_text("material", encoding="utf-8")
            if self._backend_combo:
                avail = getattr(self, "_available_backends", get_available_backends())
                b_idx = next((i for i, (val, _) in enumerate(avail) if val == backend), 0)
                self._backend_combo.set_selected(b_idx)

            # mpvpaper-daemon controls
            if self._mpv_colorgen:
                self._mpv_colorgen.set_active_silent(bool(mpv_cfg.get("enable_colorgen", True)))
            if self._mpv_autopause:
                self._mpv_autopause.set_active_silent(bool(mpv_cfg.get("auto_pause", True)))
            if self._mpv_automode:
                am = mpv_cfg.get("auto_mode", "full")
                a_idx = next((i for i, (val, _) in enumerate(AUTO_MODES) if val == am), 0)
                self._mpv_automode.set_selected(a_idx)
            if self._mpv_notif:
                self._mpv_notif.set_active_silent(bool(mpv_cfg.get("notifications", True)))
            if self._mpv_crf:
                self._mpv_crf.set_value_silent(float(mpv_cfg.get("ffmpeg_crf", 20)))
            if self._wall_trans_combo:
                tt = str(mpv_cfg.get("transition_type", "gpu_fade") or "gpu_fade")
                t_idx = next((i for i, (val, _) in enumerate(WALLPAPER_TRANSITIONS) if val == tt), 0)
                self._wall_trans_combo.set_selected(t_idx)
            if self._wall_trans_dur:
                self._wall_trans_dur.set_value_silent(float(mpv_cfg.get("transition_duration", 0.65)))
            if self._wall_trans_cursor:
                self._wall_trans_cursor.set_active_silent(bool(mpv_cfg.get("transition_from_cursor", True)))

            self._refresh_swatches()
        finally:
            self._updating = False

    def _sync_source_visibility(self) -> None:
        is_auto = self._source_mode == "auto_wallpaper"
        if self._extract_wall_row:
            self._extract_wall_row.set_visible(is_auto)
        if self._palette_group:
            # Keep manual palette controls interactive even when auto_wallpaper is active
            # so clicking any preset, custom color, or picker switches immediately.
            self._palette_group.set_sensitive(True)
            self._palette_group.set_description(
                "Toca cualquier color para cambiar a paleta manual al instante"
                if is_auto
                else "Paleta manual activa · Selecciona un color base o toma uno de la pantalla"
            )

    def _on_color_applied(self, ok: bool = True, _out: str = "", _err: str = "") -> None:
        if ok and self._theme_manager is not None:
            self._theme_manager.apply()
        self.refresh()

    def _reapply_current_color_mode(self) -> None:
        if self._source_mode == "auto_wallpaper":
            self._apply_auto_from_wallpaper()
        else:
            run_cmd_async([str(SWITCHCOLOR_SH)], self._on_color_applied, timeout=15.0)

    def _on_visual_style_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        opts = getattr(self, "_visual_style_options", VISUAL_STYLE_OPTIONS)
        if not (0 <= idx < len(opts)):
            return
        chosen = opts[idx][0]
        self._visual_style = chosen
        write_visual_style(chosen, self._sekaipop_unit)
        if self._sekaipop_unit_combo:
            self._sekaipop_unit_combo.set_visible(chosen == "sekaipop")
        if self._theme_manager is not None:
            self._theme_manager.apply()
        ags_eval(f"globalThis.setVisualStyle && globalThis.setVisualStyle('{chosen}')", async_call=True)
        apply_hypr_visual_style(chosen)
        if chosen == "sekaipop" and self._sekaipop_unit != "auto":
            unit_hex = next((hx for uid, _, hx in SEKAIPOP_UNIT_PRESETS if uid == self._sekaipop_unit), "")
            if unit_hex:
                self._apply_manual_hex(unit_hex)

    def _on_sekaipop_unit_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        if not (0 <= idx < len(SEKAIPOP_UNIT_PRESETS)):
            return
        unit_id, _lbl, unit_hex = SEKAIPOP_UNIT_PRESETS[idx]
        self._sekaipop_unit = unit_id
        write_visual_style(self._visual_style, unit_id)
        if self._visual_style != "sekaipop":
            return
        if unit_id == "auto":
            self._source_mode = "auto_wallpaper"
            write_color_source_mode("auto_wallpaper")
            write_mpvpaper_config({"enable_colorgen": True})
            self._apply_auto_from_wallpaper()
        elif unit_hex:
            self._apply_manual_hex(unit_hex)

    def _on_source_mode_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        if idx == 0:
            self._source_mode = "auto_wallpaper"
            write_color_source_mode("auto_wallpaper")
            write_mpvpaper_config({"enable_colorgen": True})
            if self._mpv_colorgen:
                self._mpv_colorgen.set_active_silent(True)
            self._sync_source_visibility()
            self._apply_auto_from_wallpaper()
        else:
            self._source_mode = "manual_palette"
            write_color_source_mode("manual_palette", read_color_hex())
            write_mpvpaper_config({"enable_colorgen": False})
            if self._mpv_colorgen:
                self._mpv_colorgen.set_active_silent(False)
            self._sync_source_visibility()
            run_cmd_async([str(SWITCHCOLOR_SH)], self._on_color_applied, timeout=15.0)

    def _apply_auto_from_wallpaper(self) -> None:
        img = resolve_mpvpaper_image_path()
        if not img:
            return
        run_cmd_async([str(COLORGEN_SH), img, "--apply"], self._on_color_applied, timeout=20.0)

    def _apply_manual_hex(self, hex_color: str) -> None:
        self._source_mode = "manual_palette"
        write_color_source_mode("manual_palette", hex_color)
        write_mpvpaper_config({"enable_colorgen": False})
        write_color_hex(hex_color)
        self._updating = True
        try:
            if self._source_combo:
                self._source_combo.set_selected(1)
            if self._mpv_colorgen:
                self._mpv_colorgen.set_active_silent(False)
        finally:
            self._updating = False
        self._sync_source_visibility()
        run_cmd_async([str(SWITCHCOLOR_SH), hex_color], self._on_color_applied, timeout=15.0)

    def _on_custom_color_picked(self, hex_color: str) -> None:
        if self._updating:
            return
        self._apply_manual_hex(hex_color)

    def _on_dark_toggled(self, dark: bool) -> None:
        _, transp, scheme = read_colormode()
        write_colormode("dark" if dark else "light", transp, scheme)
        self._reapply_current_color_mode()

    def _on_transp_toggled(self, transparent: bool) -> None:
        mode, _, scheme = read_colormode()
        write_colormode(mode, "transparent" if transparent else "opaque", scheme)
        self._reapply_current_color_mode()

    def _on_scheme_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(SCHEME_OPTIONS):
            scheme = SCHEME_OPTIONS[idx][0]
            mode, transp, _ = read_colormode()
            write_colormode(mode, transp, scheme)
            self._scheme_id = scheme
            self._reapply_current_color_mode()

    def _on_backend_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        avail = getattr(self, "_available_backends", get_available_backends())
        idx = combo.get_selected()
        if 0 <= idx < len(avail):
            chosen = avail[idx][0]
            if chosen == "pywal" and not is_pywal_available():
                chosen = "material"
            COLORBACKEND_FILE.parent.mkdir(parents=True, exist_ok=True)
            COLORBACKEND_FILE.write_text(chosen, encoding="utf-8")
            self._reapply_current_color_mode()

    def _on_mpv_colorgen_toggled(self, enabled: bool) -> None:
        write_mpvpaper_config({"enable_colorgen": enabled})
        self._source_mode = "auto_wallpaper" if enabled else "manual_palette"
        write_color_source_mode(self._source_mode)
        self.refresh()
        if enabled:
            self._apply_auto_from_wallpaper()

    def _on_mpv_automode_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(AUTO_MODES):
            write_mpvpaper_config({"auto_mode": AUTO_MODES[idx][0]})

    def _on_wall_trans_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(WALLPAPER_TRANSITIONS):
            chosen = WALLPAPER_TRANSITIONS[idx][0]
            write_mpvpaper_config({
                "transition_type": chosen,
                "static_backend": "gpu",
            })

    def _pick_wallpaper_file(self) -> None:
        if self._wall_picture is None:
            return
        root = self._wall_picture.get_root()
        is_layer_panel = isinstance(root, Gtk.Window) and root.has_css_class("control-center-window")
        parent: Gtk.Window | None = None
        if isinstance(root, Gtk.Window):
            if is_layer_panel:
                if hasattr(root, "close_panel"):
                    root.close_panel()
                else:
                    root.set_visible(False)
                parent = None
            else:
                parent = root

        dialog = Gtk.FileDialog(title="Seleccionar imagen o video de fondo")
        media_filter = Gtk.FileFilter()
        media_filter.set_name("Imágenes y videos")
        media_filter.add_mime_type("image/*")
        media_filter.add_mime_type("video/*")
        for pat in (
            "*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif", "*.bmp", "*.mp4", "*.mkv", "*.webm",
            "*.PNG", "*.JPG", "*.JPEG", "*.WEBP", "*.GIF", "*.BMP", "*.MP4", "*.MKV", "*.WEBM",
        ):
            media_filter.add_pattern(pat)

        all_filter = Gtk.FileFilter()
        all_filter.set_name("Todos los archivos")
        all_filter.add_pattern("*")

        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(media_filter)
        filters.append(all_filter)
        dialog.set_filters(filters)
        dialog.set_default_filter(media_filter)

        def _done(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                gfile = dlg.open_finish(res)
                if gfile and gfile.get_path():
                    self._run_wallpaper_cmd([str(WALLSET_SH), gfile.get_path()])
            except Exception:
                pass

        dialog.open(parent, None, _done)

    def _run_wallpaper_cmd(self, cmd: list[str]) -> None:
        if self._wall_meta_lbl:
            self._wall_meta_lbl.set_text("Aplicando fondo...")

        def _after_wallpaper(ok: bool, _out: str, err: str) -> None:
            if not ok:
                if self._wall_meta_lbl:
                    msg = (err or "No se pudo cambiar el fondo").splitlines()[-1]
                    self._wall_meta_lbl.set_text(f"Error: {msg[:60]}")
                return

            self.refresh()
            if self._source_mode == "auto_wallpaper":
                def _delayed_sync() -> bool:
                    if self._theme_manager is not None:
                        self._theme_manager.apply()
                    self.refresh()
                    return False

                GLib.timeout_add(1500, _delayed_sync)

        run_cmd_async(cmd, _after_wallpaper, timeout=30.0)
