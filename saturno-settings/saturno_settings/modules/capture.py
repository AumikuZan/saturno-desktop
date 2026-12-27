"""Screen Recording & Screenshot Settings module (`Grabaciones y capturas`)."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
from gi.repository import Adw, Gio, Gtk

from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.screen_recorder import (
    DEFAULT_CAPTURE_SETTINGS,
    DEFAULT_RECORDER_PREFS,
    ScreenRecorder,
    apply_quality_profile,
    estimate_mb_per_minute,
    format_capture_profile_summary,
    load_capture_settings,
    load_recorder_prefs,
    open_screenshots_folder,
    save_capture_settings,
    save_recorder_prefs,
    take_screenshot,
)
from ..core.widgets import GuardedSwitchRow, SliderRow

_PROFILE_OPTIONS = [
    ("rapido", "Rápido (ligero, bajo uso de CPU)"),
    ("medio", "Medio (equilibrado · recomendado)"),
    ("calidad", "Calidad (alta nitidez)"),
    ("placebo", "Placebo (máxima calidad y peso)"),
    ("custom", "Personalizado (opciones avanzadas)"),
]
_AREA_OPTIONS = [
    ("fullscreen", "Pantalla completa"),
    ("region", "Región seleccionada"),
]
_SS_AREA_OPTIONS = [
    ("region", "Región seleccionada"),
    ("fullscreen", "Pantalla completa"),
]
_AUDIO_OPTIONS = [
    ("system", "Audio del sistema"),
    ("mic", "Micrófono"),
    ("none", "Sin audio"),
]
_FPS_OPTIONS = [
    (24, "24 FPS"),
    (30, "30 FPS"),
    (60, "60 FPS"),
]
_COUNTDOWN_OPTIONS = [
    (0, "Sin espera"),
    (3, "3 segundos"),
    (5, "5 segundos"),
]
_RATE_CONTROL_OPTIONS = [
    ("crf", "Calidad constante (CRF)"),
    ("crf_capped", "CRF con tope de bitrate"),
    ("cbr", "Bitrate constante (CBR)"),
]
_CODEC_OPTIONS = [
    ("libx264", "H.264 (libx264)"),
    ("libx265", "H.265 (libx265)"),
]
_PRESET_OPTIONS = [
    ("ultrafast", "ultrafast"),
    ("superfast", "superfast"),
    ("veryfast", "veryfast"),
    ("faster", "faster"),
    ("fast", "fast"),
    ("medium", "medium"),
    ("slow", "slow"),
]
_TUNE_OPTIONS = [
    ("film", "film"),
    ("stillimage", "stillimage"),
    ("animation", "animation"),
    ("zerolatency", "zerolatency"),
    ("none", "Ninguno"),
]
_PIXFMT_OPTIONS = [
    ("yuv420p", "yuv420p (compatible)"),
    ("yuv444p", "yuv444p (texto nítido)"),
]
_SS_FORMAT_OPTIONS = [
    ("png", "PNG (sin pérdida)"),
    ("jpeg", "JPEG (ligero)"),
]


def _index_of(options: list[tuple], value: object) -> int:
    for idx, (val, _) in enumerate(options):
        if val == value:
            return idx
    return 0


class CaptureModule(SettingsModule):
    meta = ModuleMeta(
        id="capture",
        title="Grabaciones y capturas",
        subtitle_default="Rápido, medio, calidad, placebo y capturas",
        icon_name="camera-video-symbolic",
        badge_style="rose",
        aliases=(
            "record",
            "recorder",
            "recording",
            "grabacion",
            "grabaciones",
            "grabar",
            "captura",
            "capturas",
            "screenshot",
            "screenshots",
            "rate",
            "bitrate",
            "crf",
            "fps",
            "codec",
            "placebo",
            "wf-recorder",
            "grim",
        ),
        section="hardware",
        order=35,
    )

    def __init__(self) -> None:
        super().__init__()
        self._recorder = ScreenRecorder()
        self._recorder.on_state_changed(self._on_recorder_state_changed)
        self._prefs: dict = load_recorder_prefs()
        self._settings: dict = load_capture_settings()
        self._updating: bool = False

        self._rec_btn: Gtk.Button | None = None
        self._profile_summary_row: Adw.ActionRow | None = None
        self._profile_row: Adw.ComboRow | None = None
        self._area_row: Adw.ComboRow | None = None
        self._audio_row: Adw.ComboRow | None = None
        self._fps_row: Adw.ComboRow | None = None
        self._countdown_row: Adw.ComboRow | None = None

        # Advanced encoding rows (collapsed inside Adw.ExpanderRow)
        self._adv_expander: Adw.ExpanderRow | None = None
        self._rc_row: Adw.ComboRow | None = None
        self._crf_row: SliderRow | None = None
        self._bitrate_row: SliderRow | None = None
        self._codec_row: Adw.ComboRow | None = None
        self._preset_row: Adw.ComboRow | None = None
        self._tune_row: Adw.ComboRow | None = None
        self._bframes_row: SliderRow | None = None
        self._pixfmt_row: Adw.ComboRow | None = None
        self._audio_br_row: SliderRow | None = None
        self._no_damage_row: GuardedSwitchRow | None = None

        # Screenshot rows
        self._ss_area_row: Adw.ComboRow | None = None
        self._ss_cd_row: Adw.ComboRow | None = None
        self._ss_fmt_row: Adw.ComboRow | None = None
        self._ss_jpeg_row: SliderRow | None = None
        self._ss_png_row: SliderRow | None = None
        self._ss_cursor_row: GuardedSwitchRow | None = None
        self._ss_copy_row: GuardedSwitchRow | None = None
        self._ss_save_row: GuardedSwitchRow | None = None

        # Folder rows
        self._rec_dir_row: Adw.ActionRow | None = None
        self._ss_dir_row: Adw.ActionRow | None = None

    def get_live_summary(self) -> str:
        return format_capture_profile_summary(self._prefs, self._settings)

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(self.meta.id, "Perfil de grabación", "Rápido, Medio, Calidad o Placebo con peso estimado por minuto", ("perfil", "rapido", "medio", "calidad", "placebo", "peso", "mb"), "camera-video-symbolic"),
            SearchEntry(self.meta.id, "Opciones avanzadas de rate / CRF / CBR", "Bitrate, códec, preset, tune, B-frames y audio", ("rate", "bitrate", "crf", "cbr", "codec", "h264", "h265", "preset", "tune", "bframes", "wf-recorder"), "applications-multimedia-symbolic"),
            SearchEntry(self.meta.id, "Capturas de pantalla", "Formato PNG/JPEG, cursor, portapapeles y carpeta", ("captura", "capturas", "screenshot", "grim", "png", "jpeg", "cursor"), "camera-photo-symbolic"),
            SearchEntry(self.meta.id, "Carpetas de guardado", "Ubicación de grabaciones y capturas", ("carpeta", "videos", "imagenes", "ruta"), "folder-videos-symbolic"),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)

        # ── 1. Quick actions & live size estimate ──────────────────────
        actions_group = Adw.PreferencesGroup(title="Acciones rápidas")

        self._profile_summary_row = Adw.ActionRow(
            title="Grabación de pantalla",
            subtitle=self.get_live_summary(),
        )
        self._profile_summary_row.add_prefix(Gtk.Image.new_from_icon_name("camera-video-symbolic"))
        self._rec_btn = Gtk.Button(label="Grabar", valign=Gtk.Align.CENTER)
        self._rec_btn.add_css_class("destructive-action")
        self._rec_btn.add_css_class("pill")
        self._rec_btn.connect("clicked", self._on_record_clicked)
        self._profile_summary_row.add_suffix(self._rec_btn)
        actions_group.add(self._profile_summary_row)

        ss_action_row = Adw.ActionRow(
            title="Captura de pantalla",
            subtitle="Captura instantánea con grim",
        )
        ss_action_row.add_prefix(Gtk.Image.new_from_icon_name("camera-photo-symbolic"))
        ss_btn = Gtk.Button(label="Capturar", valign=Gtk.Align.CENTER)
        ss_btn.add_css_class("suggested-action")
        ss_btn.add_css_class("pill")
        ss_btn.connect("clicked", self._on_screenshot_clicked)
        ss_action_row.add_suffix(ss_btn)
        actions_group.add(ss_action_row)
        page.add(actions_group)

        # ── 2. Recording (simple) ──────────────────────────────────────
        rec_group = Adw.PreferencesGroup(title="Grabación")

        self._profile_row = self._make_combo_row(
            "Calidad",
            estimate_mb_per_minute(self._prefs, self._settings),
            "applications-multimedia-symbolic",
            _PROFILE_OPTIONS,
            self._on_profile_selected,
        )
        self._area_row = self._make_combo_row(
            "Área",
            "Monitor activo o región",
            "video-display-symbolic",
            _AREA_OPTIONS,
            lambda val: self._update_pref("area", val),
        )
        self._audio_row = self._make_combo_row(
            "Audio",
            "Pista de sonido en el video",
            "audio-speakers-symbolic",
            _AUDIO_OPTIONS,
            lambda val: self._update_pref("audio", val),
        )
        self._fps_row = self._make_combo_row(
            "FPS",
            "Cuadros por segundo",
            "camera-video-symbolic",
            _FPS_OPTIONS,
            lambda val: self._update_pref("fps", val),
        )
        self._countdown_row = self._make_combo_row(
            "Temporizador",
            "Espera antes de grabar",
            "alarm-symbolic",
            _COUNTDOWN_OPTIONS,
            lambda val: self._update_pref("countdown", val),
        )
        for row in (self._profile_row, self._area_row, self._audio_row, self._fps_row, self._countdown_row):
            rec_group.add(row)

        # Collapsed Advanced Encoding expander inside Grabación
        self._adv_expander = Adw.ExpanderRow(
            title="Opciones avanzadas",
            subtitle="Rate, bitrate, CRF, códec, preset y B-frames",
        )
        self._adv_expander.add_prefix(Gtk.Image.new_from_icon_name("preferences-system-symbolic"))
        self._adv_expander.set_expanded(False)

        self._rc_row = self._make_combo_row(
            "Control de tasa (Rate)",
            "CRF variable, CRF con tope o CBR constante",
            "applications-multimedia-symbolic",
            _RATE_CONTROL_OPTIONS,
            lambda val: self._update_setting("rate_control", val),
        )
        self._crf_row = SliderRow(
            title="CRF",
            subtitle="Menor = más calidad y peso (25–28 recomendado)",
            icon_name="image-x-generic-symbolic",
            min_val=16,
            max_val=38,
            step=1,
            value=self._settings["crf"],
            unit="",
            on_change=lambda v: self._update_setting("crf", int(round(v))),
            debounce_ms=80,
        )
        self._bitrate_row = SliderRow(
            title="Bitrate",
            subtitle="Bitrate objetivo (CBR) o tope máximo",
            icon_name="applications-multimedia-symbolic",
            min_val=500,
            max_val=25000,
            step=250,
            value=self._settings["bitrate_kbps"],
            unit=" kbps",
            on_change=lambda v: self._update_setting("bitrate_kbps", int(round(v / 250) * 250)),
            debounce_ms=80,
        )
        self._codec_row = self._make_combo_row(
            "Códec",
            "H.264 compatible o H.265 más compacto",
            "camera-video-symbolic",
            _CODEC_OPTIONS,
            lambda val: self._update_setting("codec", val),
        )
        self._preset_row = self._make_combo_row(
            "Preset",
            "Más lento = menor peso con igual calidad",
            "preferences-system-symbolic",
            _PRESET_OPTIONS,
            lambda val: self._update_setting("preset", val),
        )
        self._tune_row = self._make_combo_row(
            "Tune (H.264)",
            "film/stillimage habilitan MB-tree",
            "preferences-system-symbolic",
            _TUNE_OPTIONS,
            lambda val: self._update_setting("tune", val),
        )
        self._bframes_row = SliderRow(
            title="B-frames (H.264)",
            subtitle="Mejora la compresión en pantalla",
            icon_name="applications-multimedia-symbolic",
            min_val=0,
            max_val=4,
            step=1,
            value=self._settings["bframes"],
            unit="",
            on_change=lambda v: self._update_setting("bframes", int(round(v))),
            debounce_ms=80,
        )
        self._pixfmt_row = self._make_combo_row(
            "Formato de píxel",
            "yuv420p compatible · yuv444p texto nítido",
            "image-x-generic-symbolic",
            _PIXFMT_OPTIONS,
            lambda val: self._update_setting("pixel_format", val),
        )
        self._audio_br_row = SliderRow(
            title="Bitrate de audio",
            subtitle="Audio AAC en la grabación",
            icon_name="audio-speakers-symbolic",
            min_val=64,
            max_val=320,
            step=32,
            value=self._settings["audio_bitrate_kbps"],
            unit=" kbps",
            on_change=lambda v: self._update_setting("audio_bitrate_kbps", int(round(v / 32) * 32)),
            debounce_ms=80,
        )
        self._no_damage_row = GuardedSwitchRow(
            title="Sin detección de cambios (-D)",
            subtitle="Graba frames continuos aunque la pantalla no cambie",
            icon_name="video-display-symbolic",
            active=bool(self._settings["no_damage"]),
            on_toggle=lambda on: self._update_setting("no_damage", bool(on)),
        )
        reset_row = Adw.ActionRow(title="Restablecer perfil Medio")
        reset_row.add_prefix(Gtk.Image.new_from_icon_name("view-refresh-symbolic"))
        reset_btn = Gtk.Button(label="Restablecer", valign=Gtk.Align.CENTER)
        reset_btn.add_css_class("flat")
        reset_btn.connect("clicked", self._on_reset_defaults)
        reset_row.add_suffix(reset_btn)

        for row in (
            self._rc_row,
            self._crf_row,
            self._bitrate_row,
            self._codec_row,
            self._preset_row,
            self._tune_row,
            self._bframes_row,
            self._pixfmt_row,
            self._audio_br_row,
            self._no_damage_row,
            reset_row,
        ):
            self._adv_expander.add_row(row)
        rec_group.add(self._adv_expander)
        page.add(rec_group)

        # ── 3. Screenshots (simple) ────────────────────────────────────
        ss_group = Adw.PreferencesGroup(title="Capturas de pantalla")

        self._ss_area_row = self._make_combo_row(
            "Área",
            "Región o monitor completo",
            "edit-select-all-symbolic",
            _SS_AREA_OPTIONS,
            lambda val: self._update_setting("screenshot_area", val),
        )
        self._ss_fmt_row = self._make_combo_row(
            "Formato",
            "PNG sin pérdida o JPEG ligero",
            "image-x-generic-symbolic",
            _SS_FORMAT_OPTIONS,
            lambda val: self._update_setting("screenshot_format", val),
        )
        self._ss_jpeg_row = SliderRow(
            title="Calidad JPEG",
            subtitle="Solo aplica a capturas JPEG",
            icon_name="camera-photo-symbolic",
            min_val=50,
            max_val=100,
            step=2,
            value=self._settings["screenshot_jpeg_quality"],
            unit="%",
            on_change=lambda v: self._update_setting("screenshot_jpeg_quality", int(round(v))),
            debounce_ms=80,
        )
        self._ss_png_row = SliderRow(
            title="Compresión PNG",
            subtitle="0 = rápido · 9 = más compacto",
            icon_name="camera-photo-symbolic",
            min_val=0,
            max_val=9,
            step=1,
            value=self._settings["screenshot_png_level"],
            unit="",
            on_change=lambda v: self._update_setting("screenshot_png_level", int(round(v))),
            debounce_ms=80,
        )
        self._ss_cd_row = self._make_combo_row(
            "Temporizador",
            "Espera antes de capturar",
            "alarm-symbolic",
            _COUNTDOWN_OPTIONS,
            lambda val: self._update_setting("screenshot_countdown", val),
        )
        self._ss_cursor_row = GuardedSwitchRow(
            title="Incluir cursor",
            subtitle="Muestra el puntero en la captura",
            icon_name="camera-photo-symbolic",
            active=bool(self._settings["screenshot_include_cursor"]),
            on_toggle=lambda on: self._update_setting("screenshot_include_cursor", bool(on)),
        )
        self._ss_copy_row = GuardedSwitchRow(
            title="Copiar al portapapeles",
            subtitle="Lista para pegar con Ctrl+V",
            icon_name="edit-copy-symbolic",
            active=bool(self._settings["screenshot_copy"]),
            on_toggle=lambda on: self._update_setting("screenshot_copy", bool(on)),
        )
        self._ss_save_row = GuardedSwitchRow(
            title="Guardar archivo",
            subtitle="Guarda una copia en la carpeta de capturas",
            icon_name="document-save-symbolic",
            active=bool(self._settings["screenshot_save"]),
            on_toggle=lambda on: self._update_setting("screenshot_save", bool(on)),
        )

        for row in (
            self._ss_area_row,
            self._ss_fmt_row,
            self._ss_jpeg_row,
            self._ss_png_row,
            self._ss_cd_row,
            self._ss_cursor_row,
            self._ss_copy_row,
            self._ss_save_row,
        ):
            ss_group.add(row)
        page.add(ss_group)

        # ── 4. Folders ─────────────────────────────────────────────────
        dirs_group = Adw.PreferencesGroup(title="Carpetas")

        self._rec_dir_row = Adw.ActionRow(
            title="Grabaciones",
            subtitle=self._settings["recordings_dir"],
        )
        self._rec_dir_row.add_prefix(Gtk.Image.new_from_icon_name("folder-videos-symbolic"))
        rec_open_btn = Gtk.Button(label="Abrir", valign=Gtk.Align.CENTER)
        rec_open_btn.add_css_class("flat")
        rec_open_btn.connect("clicked", lambda *_: self._recorder.open_recordings_folder())
        rec_pick_btn = Gtk.Button(label="Cambiar…", valign=Gtk.Align.CENTER)
        rec_pick_btn.add_css_class("flat")
        rec_pick_btn.connect("clicked", lambda *_: self._pick_folder("recordings_dir", "Elegir carpeta de grabaciones"))
        self._rec_dir_row.add_suffix(rec_open_btn)
        self._rec_dir_row.add_suffix(rec_pick_btn)
        dirs_group.add(self._rec_dir_row)

        self._ss_dir_row = Adw.ActionRow(
            title="Capturas",
            subtitle=self._settings["screenshots_dir"],
        )
        self._ss_dir_row.add_prefix(Gtk.Image.new_from_icon_name("folder-pictures-symbolic"))
        ss_open_btn = Gtk.Button(label="Abrir", valign=Gtk.Align.CENTER)
        ss_open_btn.add_css_class("flat")
        ss_open_btn.connect("clicked", lambda *_: open_screenshots_folder())
        ss_pick_btn = Gtk.Button(label="Cambiar…", valign=Gtk.Align.CENTER)
        ss_pick_btn.add_css_class("flat")
        ss_pick_btn.connect("clicked", lambda *_: self._pick_folder("screenshots_dir", "Elegir carpeta de capturas"))
        self._ss_dir_row.add_suffix(ss_open_btn)
        self._ss_dir_row.add_suffix(ss_pick_btn)
        dirs_group.add(self._ss_dir_row)
        page.add(dirs_group)

        self._sync_widgets()
        self._sync_recorder_button(self._recorder.get_status())
        return page

    def _make_combo_row(
        self,
        title: str,
        subtitle: str,
        icon_name: str,
        options: list[tuple],
        on_pick,
    ) -> Adw.ComboRow:
        model = Gtk.StringList.new([lbl for _, lbl in options])
        row = Adw.ComboRow(title=title, subtitle=subtitle, model=model)
        row.add_prefix(Gtk.Image.new_from_icon_name(icon_name))

        def _on_selected(combo: Adw.ComboRow, _param) -> None:
            if self._updating:
                return
            idx = int(combo.get_selected())
            if 0 <= idx < len(options):
                on_pick(options[idx][0])

        row.connect("notify::selected", _on_selected)
        return row

    def _on_profile_selected(self, profile_key: str) -> None:
        if profile_key == "custom":
            if self._adv_expander is not None:
                self._adv_expander.set_expanded(True)
            return
        self._settings = save_capture_settings(apply_quality_profile(self._settings, profile_key))
        self._sync_widgets()

    def _update_pref(self, key: str, value: object) -> None:
        self._prefs[key] = value
        self._prefs = save_recorder_prefs(self._prefs)
        self._sync_summary()

    def _update_setting(self, key: str, value: object) -> None:
        self._settings[key] = value
        self._settings = save_capture_settings(self._settings)
        self._updating = True
        try:
            if self._profile_row is not None:
                self._profile_row.set_selected(_index_of(_PROFILE_OPTIONS, self._settings["quality_profile"]))
        finally:
            self._updating = False
        self._sync_sensitivity()
        self._sync_summary()

    def _sync_summary(self) -> None:
        est = estimate_mb_per_minute(self._prefs, self._settings)
        if self._profile_summary_row is not None:
            self._profile_summary_row.set_subtitle(self.get_live_summary())
        if self._profile_row is not None:
            self._profile_row.set_subtitle(f"Peso estimado: {est}")

    def _sync_sensitivity(self) -> None:
        rc = self._settings["rate_control"]
        is_x264 = self._settings["codec"] == "libx264"
        is_jpeg = self._settings["screenshot_format"] == "jpeg"

        if self._crf_row is not None:
            self._crf_row.set_visible(rc in ("crf", "crf_capped"))
        if self._bitrate_row is not None:
            self._bitrate_row.set_visible(rc in ("cbr", "crf_capped"))
            self._bitrate_row.set_subtitle(
                "Bitrate constante objetivo (CBR)" if rc == "cbr" else "Tope máximo en movimiento intenso"
            )
        if self._tune_row is not None:
            self._tune_row.set_sensitive(is_x264)
        if self._bframes_row is not None:
            self._bframes_row.set_sensitive(is_x264)
        if self._ss_jpeg_row is not None:
            self._ss_jpeg_row.set_visible(is_jpeg)
        if self._ss_png_row is not None:
            self._ss_png_row.set_visible(not is_jpeg)

    def _sync_widgets(self) -> None:
        self._updating = True
        try:
            if self._profile_row is not None:
                self._profile_row.set_selected(_index_of(_PROFILE_OPTIONS, self._settings["quality_profile"]))
            if self._area_row is not None:
                self._area_row.set_selected(_index_of(_AREA_OPTIONS, self._prefs["area"]))
            if self._audio_row is not None:
                self._audio_row.set_selected(_index_of(_AUDIO_OPTIONS, self._prefs["audio"]))
            if self._fps_row is not None:
                self._fps_row.set_selected(_index_of(_FPS_OPTIONS, self._prefs["fps"]))
            if self._countdown_row is not None:
                self._countdown_row.set_selected(_index_of(_COUNTDOWN_OPTIONS, self._prefs["countdown"]))
            if self._rc_row is not None:
                self._rc_row.set_selected(_index_of(_RATE_CONTROL_OPTIONS, self._settings["rate_control"]))
            if self._crf_row is not None:
                self._crf_row.set_value_silent(self._settings["crf"])
            if self._bitrate_row is not None:
                self._bitrate_row.set_value_silent(self._settings["bitrate_kbps"])
            if self._codec_row is not None:
                self._codec_row.set_selected(_index_of(_CODEC_OPTIONS, self._settings["codec"]))
            if self._preset_row is not None:
                self._preset_row.set_selected(_index_of(_PRESET_OPTIONS, self._settings["preset"]))
            if self._tune_row is not None:
                self._tune_row.set_selected(_index_of(_TUNE_OPTIONS, self._settings["tune"]))
            if self._bframes_row is not None:
                self._bframes_row.set_value_silent(self._settings["bframes"])
            if self._pixfmt_row is not None:
                self._pixfmt_row.set_selected(_index_of(_PIXFMT_OPTIONS, self._settings["pixel_format"]))
            if self._audio_br_row is not None:
                self._audio_br_row.set_value_silent(self._settings["audio_bitrate_kbps"])
            if self._no_damage_row is not None:
                self._no_damage_row.set_active_silent(bool(self._settings["no_damage"]))
            if self._ss_area_row is not None:
                self._ss_area_row.set_selected(_index_of(_SS_AREA_OPTIONS, self._settings["screenshot_area"]))
            if self._ss_cd_row is not None:
                self._ss_cd_row.set_selected(_index_of(_COUNTDOWN_OPTIONS, self._settings["screenshot_countdown"]))
            if self._ss_fmt_row is not None:
                self._ss_fmt_row.set_selected(_index_of(_SS_FORMAT_OPTIONS, self._settings["screenshot_format"]))
            if self._ss_jpeg_row is not None:
                self._ss_jpeg_row.set_value_silent(self._settings["screenshot_jpeg_quality"])
            if self._ss_png_row is not None:
                self._ss_png_row.set_value_silent(self._settings["screenshot_png_level"])
            if self._ss_cursor_row is not None:
                self._ss_cursor_row.set_active_silent(bool(self._settings["screenshot_include_cursor"]))
            if self._ss_copy_row is not None:
                self._ss_copy_row.set_active_silent(bool(self._settings["screenshot_copy"]))
            if self._ss_save_row is not None:
                self._ss_save_row.set_active_silent(bool(self._settings["screenshot_save"]))
            if self._rec_dir_row is not None:
                self._rec_dir_row.set_subtitle(self._settings["recordings_dir"])
            if self._ss_dir_row is not None:
                self._ss_dir_row.set_subtitle(self._settings["screenshots_dir"])
            self._sync_sensitivity()
            self._sync_summary()
        finally:
            self._updating = False

    def _on_reset_defaults(self, *_args) -> None:
        rec_dir = self._settings["recordings_dir"]
        ss_dir = self._settings["screenshots_dir"]
        self._settings = save_capture_settings({
            **DEFAULT_CAPTURE_SETTINGS,
            "recordings_dir": rec_dir,
            "screenshots_dir": ss_dir,
        })
        self._prefs = save_recorder_prefs({
            **DEFAULT_RECORDER_PREFS,
            "fps": 30,
        })
        self._sync_widgets()

    def _pick_folder(self, key: str, title: str) -> None:
        dialog = Gtk.FileDialog(title=title)
        cur_path = Path(self._settings[key])
        if cur_path.exists():
            dialog.set_initial_folder(Gio.File.new_for_path(str(cur_path)))
        parent = self._profile_summary_row.get_root() if self._profile_summary_row is not None else None

        def _on_done(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                folder = dlg.select_folder_finish(res)
                if folder and folder.get_path():
                    self._update_setting(key, folder.get_path())
                    self._sync_widgets()
            except Exception:
                pass

        dialog.select_folder(parent if isinstance(parent, Gtk.Window) else None, None, _on_done)

    def _on_record_clicked(self, *_args) -> None:
        if self._recorder.is_recording():
            self._recorder.stop()
        else:
            self._recorder.start(
                area=self._prefs["area"],
                audio=self._prefs["audio"],
                fps=self._prefs["fps"],
                countdown=self._prefs["countdown"],
            )

    def _on_screenshot_clicked(self, *_args) -> None:
        take_screenshot(
            area=self._settings["screenshot_area"],
            countdown=self._settings["screenshot_countdown"],
            copy_to_clipboard=self._settings["screenshot_copy"],
            save_to_disk=self._settings["screenshot_save"],
        )

    def _sync_recorder_button(self, status: dict) -> None:
        if self._rec_btn is None:
            return
        active = status.get("state") in ("selecting", "countdown", "recording", "stopping")
        self._rec_btn.set_label("Detener" if active else "Grabar")

    def _on_recorder_state_changed(self, status: dict) -> None:
        self._sync_recorder_button(status)

    def refresh(self) -> None:
        self._prefs = load_recorder_prefs()
        self._settings = load_capture_settings()
        self._sync_widgets()
        self._sync_recorder_button(self._recorder.get_status())
