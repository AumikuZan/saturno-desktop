"""Visual System Shortcuts Editor module (presets, custom sets & interactive key capture)."""

from __future__ import annotations

import copy
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, Gtk

from ..core.module_base import ModuleMeta, SearchEntry, SettingsModule
from ..core.shortcuts_manager import (
    BIND_TYPES,
    CATEGORIES,
    CATEGORY_ICONS,
    CATEGORY_LABELS,
    DISPATCHER_PRESETS,
    MOD_ORDER,
    ShortcutItem,
    ShortcutPreset,
    ShortcutsManager,
    format_shortcut_chips,
    gdk_event_to_shortcut,
    normalize_key,
    normalize_mods,
)
from ..core.widgets import present_inline_modal


def _build_keycap_box(mods: list[str], key: str, bind_type: str = "bind", enabled: bool = True) -> Gtk.Box:
    """Create a horizontal box of styled keycap pills (e.g. [Super] + [Shift] + [S])."""
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    box.set_valign(Gtk.Align.CENTER)
    chips = format_shortcut_chips(mods, key, bind_type)
    mod_labels = {"Super", "Ctrl", "Alt", "Shift"}
    for idx, label in enumerate(chips):
        if idx > 0:
            plus = Gtk.Label(label="+")
            plus.add_css_class("keycap-plus")
            box.append(plus)
        cap = Gtk.Label(label=label)
        cap.add_css_class("keycap-badge")
        if label in mod_labels:
            cap.add_css_class("is-mod")
        if not enabled:
            cap.add_css_class("is-disabled")
        box.append(cap)
    return box


class ShortcutsModule(SettingsModule):
    """Visual editor for Hyprland system keybindings, presets, and user-saved sets."""

    meta = ModuleMeta(
        id="shortcuts",
        title="Atajos de teclado",
        subtitle_default="Editor visual, preconfiguraciones y conjuntos",
        icon_name="input-keyboard-symbolic",
        badge_style="amber",
        aliases=("atajos", "keybinds", "keyboard", "teclado", "keys", "shortcuts"),
        section="escritorio",
        order=50,
    )

    def __init__(self, manager: ShortcutsManager | None = None) -> None:
        super().__init__()
        self.manager = manager if manager is not None else ShortcutsManager()
        self._page_ref: Adw.PreferencesPage | None = None
        self._presets_group: Adw.PreferencesGroup | None = None
        self._preset_rows: list[Gtk.Widget] = []
        self._search_entry: Gtk.SearchEntry | None = None
        self._cat_combo: Adw.ComboRow | None = None
        self._category_groups: list[Adw.PreferencesGroup] = []
        self._filter_text: str = ""
        self._filter_cat: str = "all"
        self._updating_filters: bool = False

    def get_live_summary(self) -> str:
        active_count = sum(1 for b in self.manager.bindings if b.enabled)
        name = self.manager.get_active_profile_name()
        return f"{name} · {active_count} atajos activos"

    def get_search_entries(self) -> list[SearchEntry]:
        return [
            SearchEntry(
                self.meta.id,
                "Editor visual de atajos de teclado",
                "Personalizar combinaciones Super + tecla, comandos y acciones de Hyprland",
                ("atajos", "keybinds", "teclado", "shortcuts", "super", "combinaciones"),
                "input-keyboard-symbolic",
            ),
            SearchEntry(
                self.meta.id,
                "Preconfiguraciones de atajos (Turing / Windows)",
                "Cambiar entre atajos predeterminados de Turing Linux y estilo Windows",
                ("preset", "preconfiguracion", "windows", "default", "turing", "atajos"),
                "starred-symbolic",
            ),
            SearchEntry(
                self.meta.id,
                "Conjuntos de atajos guardados",
                "Guardar, cambiar y gestionar tus propios conjuntos de atajos",
                ("conjuntos", "perfiles", "guardar", "personalizado", "atajos"),
                "document-save-symbolic",
            ),
        ]

    def build_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=self.meta.title, icon_name=self.meta.icon_name)
        self._page_ref = page
        self._preset_rows.clear()
        self._category_groups.clear()

        # 1. Presets & User Sets Group
        self._presets_group = Adw.PreferencesGroup(
            title="Preconfiguraciones y conjuntos",
            description="Cambia de perfil al instante o guarda tu configuración actual como conjunto propio",
        )
        save_set_btn = Gtk.Button(valign=Gtk.Align.CENTER)
        save_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        save_box.append(Gtk.Image.new_from_icon_name("document-save-symbolic"))
        save_box.append(Gtk.Label(label="Guardar conjunto"))
        save_set_btn.set_child(save_box)
        save_set_btn.add_css_class("pill")
        save_set_btn.add_css_class("suggested-action")
        save_set_btn.connect("clicked", lambda *_: self._open_save_set_modal())
        self._presets_group.set_header_suffix(save_set_btn)
        page.add(self._presets_group)

        # 2. Filter & Add Group
        filter_group = Adw.PreferencesGroup(
            title="Atajos del sistema",
            description="Pulsa cualquier atajo para grabar nuevas teclas o editar su acción",
        )
        add_btn = Gtk.Button(valign=Gtk.Align.CENTER)
        add_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        add_box.append(Gtk.Image.new_from_icon_name("list-add-symbolic"))
        add_box.append(Gtk.Label(label="Nuevo atajo"))
        add_btn.set_child(add_box)
        add_btn.add_css_class("pill")
        add_btn.connect("clicked", lambda *_: self._open_shortcut_editor_modal(None))
        filter_group.set_header_suffix(add_btn)

        search_row = Adw.PreferencesRow(activatable=False, focusable=False)
        search_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        search_box.set_margin_start(10)
        search_box.set_margin_end(10)
        search_box.set_margin_top(8)
        search_box.set_margin_bottom(8)
        self._search_entry = Gtk.SearchEntry(hexpand=True)
        self._search_entry.set_placeholder_text("Filtrar por nombre, tecla o comando…")
        self._search_entry.connect("search-changed", self._on_search_changed)
        search_box.append(self._search_entry)
        search_row.set_child(search_box)
        filter_group.add(search_row)

        cat_names = ["Todas las categorías"] + [label for _, label, _ in CATEGORIES]
        self._cat_combo = Adw.ComboRow(
            title="Categoría",
            model=Gtk.StringList.new(cat_names),
        )
        self._cat_combo.add_prefix(Gtk.Image.new_from_icon_name("view-grid-symbolic"))
        self._cat_combo.connect("notify::selected", self._on_category_changed)
        filter_group.add(self._cat_combo)

        page.add(filter_group)

        self._rebuild_presets_list()
        self._rebuild_bindings_list()
        return page

    def refresh(self) -> None:
        self.manager.load()
        self._rebuild_presets_list()
        self._rebuild_bindings_list()

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._filter_text = (entry.get_text() or "").strip().lower()
        self._rebuild_bindings_list()

    def _on_category_changed(self, combo: Adw.ComboRow, _param) -> None:
        if self._updating_filters:
            return
        idx = int(combo.get_selected())
        if idx <= 0 or idx > len(CATEGORIES):
            self._filter_cat = "all"
        else:
            self._filter_cat = CATEGORIES[idx - 1][0]
        self._rebuild_bindings_list()

    def _rebuild_presets_list(self) -> None:
        if self._presets_group is None:
            return
        for row in self._preset_rows:
            self._presets_group.remove(row)
        self._preset_rows.clear()

        modified = self.manager.is_modified_from_active_profile()
        for preset in self.manager.list_presets():
            is_active = preset.id == self.manager.active_profile_id
            active_bindings_n = sum(1 for b in preset.bindings if b.enabled)
            subtitle = preset.description or f"{active_bindings_n} atajos"
            if preset.builtin:
                icon_name = "starred-symbolic" if preset.id == "turing_default" else "focus-windows-symbolic"
            else:
                icon_name = "document-save-symbolic"

            row = Adw.ActionRow(title=preset.name, subtitle=subtitle)
            row.add_prefix(Gtk.Image.new_from_icon_name(icon_name))

            suffix_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            suffix_box.set_valign(Gtk.Align.CENTER)

            if is_active:
                pill = Gtk.Label(label="Activo (editado)" if modified else "Activo")
                pill.add_css_class("preset-active-pill")
                suffix_box.append(pill)
                if modified:
                    reset_btn = Gtk.Button(
                        icon_name="view-refresh-symbolic",
                        tooltip_text="Restaurar este perfil sin cambios",
                    )
                    reset_btn.add_css_class("flat")
                    reset_btn.connect("clicked", lambda _b, pid=preset.id: self._apply_preset(pid))
                    suffix_box.append(reset_btn)
            else:
                apply_btn = Gtk.Button(label="Aplicar")
                apply_btn.add_css_class("pill")
                apply_btn.connect("clicked", lambda _b, pid=preset.id: self._apply_preset(pid))
                suffix_box.append(apply_btn)

            if not preset.builtin:
                upd_btn = Gtk.Button(
                    icon_name="document-save-symbolic",
                    tooltip_text="Sobrescribir con los atajos actuales",
                )
                upd_btn.add_css_class("flat")
                upd_btn.connect(
                    "clicked",
                    lambda _b, p=preset: self._overwrite_custom_set(p),
                )
                suffix_box.append(upd_btn)

                del_btn = Gtk.Button(
                    icon_name="user-trash-symbolic",
                    tooltip_text="Eliminar conjunto guardado",
                )
                del_btn.add_css_class("flat")
                del_btn.add_css_class("destructive-action")
                del_btn.connect("clicked", lambda _b, pid=preset.id: self._delete_custom_set(pid))
                suffix_box.append(del_btn)

            row.add_suffix(suffix_box)
            self._presets_group.add(row)
            self._preset_rows.append(row)

    def _apply_preset(self, profile_id: str) -> None:
        self.manager.apply_profile(profile_id, reload_hypr=True)
        self._rebuild_presets_list()
        self._rebuild_bindings_list()

    def _overwrite_custom_set(self, preset: ShortcutPreset) -> None:
        self.manager.save_custom_set(
            name=preset.name,
            description=preset.description,
            set_id=preset.id,
            reload_hypr=False,
        )
        self._rebuild_presets_list()

    def _delete_custom_set(self, set_id: str) -> None:
        self.manager.delete_custom_set(set_id)
        self._rebuild_presets_list()

    def _matches_filter(self, item: ShortcutItem) -> bool:
        if self._filter_cat != "all" and item.category != self._filter_cat:
            return False
        if not self._filter_text:
            return True
        chips_txt = " ".join(format_shortcut_chips(item.mods, item.key, item.bind_type))
        haystack = f"{item.title} {item.category} {CATEGORY_LABELS.get(item.category, '')} {chips_txt} {item.key} {' '.join(item.mods)} {item.dispatcher} {item.arg}".lower()
        return all(tok in haystack for tok in self._filter_text.split())

    def _rebuild_bindings_list(self) -> None:
        if self._page_ref is None:
            return
        for grp in self._category_groups:
            self._page_ref.remove(grp)
        self._category_groups.clear()

        grouped: dict[str, list[ShortcutItem]] = {}
        for item in self.manager.bindings:
            if self._matches_filter(item):
                grouped.setdefault(item.category, []).append(item)

        if not grouped:
            empty_grp = Adw.PreferencesGroup()
            empty_row = Adw.ActionRow(
                title="No se encontraron atajos",
                subtitle="Prueba con otro filtro o crea un atajo nuevo",
            )
            empty_row.add_prefix(Gtk.Image.new_from_icon_name("input-keyboard-symbolic"))
            empty_grp.add(empty_row)
            self._page_ref.add(empty_grp)
            self._category_groups.append(empty_grp)
            return

        ordered_cats = [cid for cid, _, _ in CATEGORIES]
        for extra in grouped:
            if extra not in ordered_cats:
                ordered_cats.append(extra)

        for cid in ordered_cats:
            items = grouped.get(cid)
            if not items:
                continue
            grp = Adw.PreferencesGroup(title=CATEGORY_LABELS.get(cid, cid.title()))
            icon_name = CATEGORY_ICONS.get(cid, "input-keyboard-symbolic")
            for item in items:
                action_str = f"{item.dispatcher} {item.arg}".strip()
                if not item.enabled:
                    action_str = f"Desactivado · {action_str}"
                row = Adw.ActionRow(
                    title=item.title,
                    subtitle=action_str,
                    activatable=True,
                )
                row.add_prefix(Gtk.Image.new_from_icon_name(icon_name))

                suffix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                suffix.set_valign(Gtk.Align.CENTER)
                suffix.append(_build_keycap_box(item.mods, item.key, item.bind_type, item.enabled))

                edit_btn = Gtk.Button(
                    icon_name="document-edit-symbolic",
                    tooltip_text="Editar atajo",
                    valign=Gtk.Align.CENTER,
                )
                edit_btn.add_css_class("flat")
                edit_btn.connect("clicked", lambda _b, it=item: self._open_shortcut_editor_modal(it))
                suffix.append(edit_btn)

                row.add_suffix(suffix)
                row.connect("activated", lambda _r, it=item: self._open_shortcut_editor_modal(it))
                grp.add(row)

            self._page_ref.add(grp)
            self._category_groups.append(grp)

    # ------------------------------------------------------------------
    # Modal: Save Custom Shortcut Set
    # ------------------------------------------------------------------

    def _open_save_set_modal(self) -> None:
        if self._page_ref is None:
            return

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card.set_margin_start(18)
        card.set_margin_end(18)
        card.set_margin_top(16)
        card.set_margin_bottom(16)

        hdr = Gtk.Label(label="Guardar conjunto de atajos", xalign=0)
        hdr.add_css_class("title-3")
        sub = Gtk.Label(
            label="Guarda tu configuración actual para cambiar de perfil cuando quieras.",
            xalign=0,
            wrap=True,
        )
        sub.add_css_class("dim-label")
        card.append(hdr)
        card.append(sub)

        form = Gtk.ListBox()
        form.set_selection_mode(Gtk.SelectionMode.NONE)
        form.add_css_class("boxed-list")

        name_row = Adw.EntryRow(title="Nombre del conjunto")
        desc_row = Adw.EntryRow(title="Descripción (opcional)")
        form.append(name_row)
        form.append(desc_row)
        card.append(form)

        err_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        err_lbl.add_css_class("error")
        err_lbl.set_visible(False)
        card.append(err_lbl)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.add_css_class("pill")
        save_btn = Gtk.Button(label="Guardar")
        save_btn.add_css_class("pill")
        save_btn.add_css_class("suggested-action")
        btn_box.append(cancel_btn)
        btn_box.append(save_btn)
        card.append(btn_box)

        close_fn: Callable[[], None] = present_inline_modal(self._page_ref, card, max_width=420)

        def _do_save(*_args) -> None:
            name = (name_row.get_text() or "").strip()
            if not name:
                err_lbl.set_text("Escribe un nombre para el conjunto.")
                err_lbl.set_visible(True)
                return
            self.manager.save_custom_set(
                name=name,
                description=(desc_row.get_text() or "").strip(),
                reload_hypr=False,
            )
            self._rebuild_presets_list()
            close_fn()

        cancel_btn.connect("clicked", lambda *_: close_fn())
        save_btn.connect("clicked", _do_save)
        name_row.connect("entry-activated", _do_save)
        name_row.grab_focus()

    # ------------------------------------------------------------------
    # Modal: Visual Shortcut Editor + Interactive Key Capture
    # ------------------------------------------------------------------

    def _open_shortcut_editor_modal(self, existing: ShortcutItem | None) -> None:
        if self._page_ref is None:
            return

        is_new = existing is None
        working = (
            copy.deepcopy(existing)
            if existing is not None
            else ShortcutItem(
                id="",
                title="",
                category="personalizado",
                bind_type="bind",
                mods=["SUPER"],
                key="",
                dispatcher="exec",
                arg="",
                enabled=True,
            )
        )

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card.set_margin_start(18)
        card.set_margin_end(18)
        card.set_margin_top(16)
        card.set_margin_bottom(16)

        hdr = Gtk.Label(label="Nuevo atajo" if is_new else "Editar atajo", xalign=0)
        hdr.add_css_class("title-3")
        card.append(hdr)

        # Interactive capture zone
        capture_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        capture_box.add_css_class("shortcut-capture-box")
        capture_box.set_focusable(True)

        preview_holder = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, halign=Gtk.Align.CENTER)
        capture_hint = Gtk.Label(
            label="Pulsa «Grabar teclas» y presiona la combinación deseada",
            halign=Gtk.Align.CENTER,
            wrap=True,
        )
        capture_hint.add_css_class("dim-label")
        capture_hint.add_css_class("caption")

        rec_btn = Gtk.Button(halign=Gtk.Align.CENTER)
        rec_btn.add_css_class("pill")
        rec_btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rec_btn_box.append(Gtk.Image.new_from_icon_name("input-keyboard-symbolic"))
        rec_btn_lbl = Gtk.Label(label="Grabar teclas")
        rec_btn_box.append(rec_btn_lbl)
        rec_btn.set_child(rec_btn_box)

        capture_box.append(preview_holder)
        capture_box.append(capture_hint)
        capture_box.append(rec_btn)
        card.append(capture_box)

        # Conflict banner
        conflict_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        conflict_box.add_css_class("shortcut-conflict-banner")
        conflict_box.append(Gtk.Image.new_from_icon_name("dialog-warning-symbolic"))
        conflict_lbl = Gtk.Label(label="", xalign=0, wrap=True, hexpand=True)
        conflict_box.append(conflict_lbl)
        conflict_box.set_visible(False)
        card.append(conflict_box)

        # Manual modifier toggles + key input (for fine-tuning, mouse binds, or XF86 keys)
        manual_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        mod_buttons: dict[str, Gtk.ToggleButton] = {}
        syncing = {"active": False}
        recording = {"active": False}

        for mod in MOD_ORDER:
            tb = Gtk.ToggleButton(label=mod.capitalize())
            tb.set_active(mod in working.mods)
            tb.add_css_class("pill")
            mod_buttons[mod] = tb
            manual_box.append(tb)

        key_entry = Gtk.Entry(hexpand=True, placeholder_text="Tecla (ej: Q, F4, left)")
        key_entry.set_text(working.key)
        manual_box.append(key_entry)
        card.append(manual_box)

        # Scrollable form fields
        form_scroll = Gtk.ScrolledWindow()
        form_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        form_scroll.set_max_content_height(260)
        form_scroll.set_propagate_natural_height(True)

        form = Gtk.ListBox()
        form.set_selection_mode(Gtk.SelectionMode.NONE)
        form.add_css_class("boxed-list")

        title_row = Adw.EntryRow(title="Nombre descriptivo")
        title_row.set_text(working.title)
        form.append(title_row)

        cat_ids = [cid for cid, _, _ in CATEGORIES]
        cat_row = Adw.ComboRow(
            title="Categoría",
            model=Gtk.StringList.new([lbl for _, lbl, _ in CATEGORIES]),
        )
        cat_row.set_selected(cat_ids.index(working.category) if working.category in cat_ids else len(cat_ids) - 1)
        form.append(cat_row)

        disp_ids = [d for d, _ in DISPATCHER_PRESETS]
        disp_labels = [lbl for _, lbl in DISPATCHER_PRESETS] + ["Otro dispatcher…"]
        disp_row = Adw.ComboRow(title="Acción", model=Gtk.StringList.new(disp_labels))
        if working.dispatcher in disp_ids:
            disp_row.set_selected(disp_ids.index(working.dispatcher))
        else:
            disp_row.set_selected(len(disp_ids))
        form.append(disp_row)

        custom_disp_row = Adw.EntryRow(title="Dispatcher personalizado")
        custom_disp_row.set_text(working.dispatcher if working.dispatcher not in disp_ids else "")
        custom_disp_row.set_visible(working.dispatcher not in disp_ids)
        form.append(custom_disp_row)

        arg_row = Adw.EntryRow(title="Comando o argumento")
        arg_row.set_text(working.arg)
        form.append(arg_row)

        btype_ids = [bt for bt, _ in BIND_TYPES]
        btype_row = Adw.ComboRow(
            title="Modo de activación",
            model=Gtk.StringList.new([lbl for _, lbl in BIND_TYPES]),
        )
        btype_row.set_selected(btype_ids.index(working.bind_type) if working.bind_type in btype_ids else 0)
        form.append(btype_row)

        enabled_row = Adw.SwitchRow(title="Atajo activado")
        enabled_row.set_active(working.enabled)
        if not is_new:
            form.append(enabled_row)

        form_scroll.set_child(form)
        card.append(form_scroll)

        err_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        err_lbl.add_css_class("error")
        err_lbl.set_visible(False)
        card.append(err_lbl)

        # Footer buttons
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if not is_new:
            del_btn = Gtk.Button(label="Eliminar")
            del_btn.add_css_class("pill")
            del_btn.add_css_class("destructive-action")
            footer.append(del_btn)
        else:
            del_btn = None

        spacer = Gtk.Box(hexpand=True)
        footer.append(spacer)

        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.add_css_class("pill")
        save_btn = Gtk.Button(label="Guardar")
        save_btn.add_css_class("pill")
        save_btn.add_css_class("suggested-action")
        footer.append(cancel_btn)
        footer.append(save_btn)
        card.append(footer)

        def _refresh_preview_and_conflicts() -> None:
            child = preview_holder.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                preview_holder.remove(child)
                child = nxt
            preview_holder.append(
                _build_keycap_box(working.mods, working.key, working.bind_type, enabled=True)
            )

            conflicts = self.manager.find_conflicts(
                working.mods,
                working.key,
                working.bind_type,
                exclude_id=working.id or None,
            )
            if conflicts:
                names = ", ".join(c.title for c in conflicts[:2])
                conflict_lbl.set_text(f"Conflicto con: {names}")
                conflict_box.set_visible(True)
            else:
                conflict_box.set_visible(False)

        def _set_recording(on: bool) -> None:
            recording["active"] = on
            if on:
                capture_box.add_css_class("is-recording")
                rec_btn.add_css_class("suggested-action")
                rec_btn_lbl.set_text("Escuchando teclas…")
                capture_hint.set_text("Presiona tu combinación ahora (Esc para cancelar)")
                capture_box.grab_focus()
            else:
                capture_box.remove_css_class("is-recording")
                rec_btn.remove_css_class("suggested-action")
                rec_btn_lbl.set_text("Grabar teclas")
                capture_hint.set_text("Pulsa «Grabar teclas» y presiona la combinación deseada")

        def _sync_manual_from_working() -> None:
            syncing["active"] = True
            try:
                for m, tb in mod_buttons.items():
                    tb.set_active(m in working.mods)
                key_entry.set_text(working.key)
            finally:
                syncing["active"] = False
            _refresh_preview_and_conflicts()

        def _on_manual_changed(*_args) -> None:
            if syncing["active"]:
                return
            working.mods = [m for m in MOD_ORDER if mod_buttons[m].get_active()]
            working.key = normalize_key(key_entry.get_text() or "")
            _refresh_preview_and_conflicts()

        for tb in mod_buttons.values():
            tb.connect("toggled", _on_manual_changed)
        key_entry.connect("changed", _on_manual_changed)
        btype_row.connect(
            "notify::selected",
            lambda c, _p: (
                setattr(working, "bind_type", btype_ids[int(c.get_selected())]),
                _refresh_preview_and_conflicts(),
            ),
        )
        disp_row.connect(
            "notify::selected",
            lambda c, _p: custom_disp_row.set_visible(int(c.get_selected()) >= len(disp_ids)),
        )

        # Key capture controller
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def _on_key_pressed(
            _ctrl: Gtk.EventControllerKey,
            keyval: int,
            _keycode: int,
            state: Gdk.ModifierType,
        ) -> bool:
            if not recording["active"]:
                return False
            key_name = Gdk.keyval_name(keyval)
            if key_name == "Escape" and int(state) == 0:
                _set_recording(False)
                return True
            parsed = gdk_event_to_shortcut(key_name, int(state))
            if parsed is None:
                return True
            working.mods, working.key = parsed
            _set_recording(False)
            _sync_manual_from_working()
            return True

        key_ctrl.connect("key-pressed", _on_key_pressed)
        capture_box.add_controller(key_ctrl)

        rec_btn.connect("clicked", lambda *_: _set_recording(not recording["active"]))

        _refresh_preview_and_conflicts()
        close_fn: Callable[[], None] = present_inline_modal(self._page_ref, card, max_width=480)

        def _do_save(*_args) -> None:
            working.title = (title_row.get_text() or "").strip() or "Atajo personalizado"
            working.category = cat_ids[int(cat_row.get_selected())]
            d_idx = int(disp_row.get_selected())
            working.dispatcher = (
                disp_ids[d_idx]
                if d_idx < len(disp_ids)
                else (custom_disp_row.get_text() or "").strip() or "exec"
            )
            working.arg = (arg_row.get_text() or "").strip()
            working.bind_type = btype_ids[int(btype_row.get_selected())]
            working.enabled = bool(enabled_row.get_active()) if not is_new else True
            working.mods = normalize_mods([m for m in MOD_ORDER if mod_buttons[m].get_active()])
            working.key = normalize_key(key_entry.get_text() or "")

            if not working.key:
                err_lbl.set_text("Asigna una tecla antes de guardar.")
                err_lbl.set_visible(True)
                return

            if is_new:
                self.manager.add_binding(
                    title=working.title,
                    mods=working.mods,
                    key=working.key,
                    dispatcher=working.dispatcher,
                    arg=working.arg,
                    category=working.category,
                    bind_type=working.bind_type,
                    reload_hypr=True,
                )
            else:
                self.manager.update_binding(working, reload_hypr=True)

            self._rebuild_presets_list()
            self._rebuild_bindings_list()
            close_fn()

        def _do_delete(*_args) -> None:
            if existing is not None:
                self.manager.delete_binding(existing.id, reload_hypr=True)
                self._rebuild_presets_list()
                self._rebuild_bindings_list()
            close_fn()

        cancel_btn.connect("clicked", lambda *_: close_fn())
        save_btn.connect("clicked", _do_save)
        if del_btn is not None:
            del_btn.connect("clicked", _do_delete)
