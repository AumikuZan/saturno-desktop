"""Apply live Material You palette and Turing OS Adwaita-inspired UX metrics to Kvantum MaterialAdw."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path


def get_colors_from_scss(scss_file: Path) -> dict[str, str]:
    colors: dict[str, str] = {}
    if not scss_file.exists():
        return colors
    for line in scss_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        match = re.match(r"^\$(\w+)\s*:\s*([^;]+);", line.strip())
        if match:
            colors[match.group(1)] = match.group(2).strip()
    return colors


def _set_ini_key(content: str, section: str, key: str, value: str) -> str:
    sec_pat = re.compile(rf"(^\[{re.escape(section)}\]\n)(.*?)(?=^\[|\Z)", re.MULTILINE | re.DOTALL)
    m = sec_pat.search(content)
    if not m:
        return content.rstrip() + f"\n\n[{section}]\n{key}={value}\n"
    header, body = m.group(1), m.group(2)
    key_pat = re.compile(rf"(^{re.escape(key)}=).*$", re.MULTILINE)
    if key_pat.search(body):
        new_body = key_pat.sub(lambda _match: f"{key}={value}", body, count=1)
    else:
        new_body = body.rstrip() + f"\n{key}={value}\n"
    return content[: m.start()] + header + new_body + content[m.end() :]


def _want_translucent(colors: dict[str, str], state_dir: Path) -> bool:
    lg_path = state_dir / "user" / "liquidglass.json"
    if lg_path.exists():
        try:
            data = json.loads(lg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("enabled") and data.get("windows"):
                return True
        except Exception:
            pass
    return False


def main() -> None:
    xdg_config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    xdg_state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    xdg_cache_home = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))

    config_file = xdg_config_home / "Kvantum" / "MaterialAdw" / "MaterialAdw.kvconfig"
    scss_file = xdg_state_home / "ags" / "scss" / "_material.scss"
    if not scss_file.exists():
        scss_file = xdg_cache_home / "ags" / "user" / "generated" / "material_colors.scss"

    if not config_file.exists():
        return

    colors = get_colors_from_scss(scss_file)
    content = config_file.read_text(encoding="utf-8", errors="ignore")

    # Material You color tokens mapped cleanly with high contrast
    color_mappings = {
        "window.color": "background",
        "base.color": "background",
        "alt.base.color": "surfaceContainerLow",
        "button.color": "surfaceContainer",
        "light.color": "surfaceContainerLow",
        "mid.light.color": "surfaceContainer",
        "dark.color": "surfaceContainerHighest",
        "mid.color": "surfaceContainerHigh",
        "highlight.color": "primary",
        "inactive.highlight.color": "primaryContainer",
        "text.color": "onBackground",
        "window.text.color": "onBackground",
        "button.text.color": "onBackground",
        "disabled.text.color": "outline",
        "tooltip.text.color": "onSurface",
        "highlight.text.color": "onPrimary",
        "link.color": "primary",
        "link.visited.color": "tertiary",
        "progress.indicator.text.color": "onPrimary",
        "text.normal.color": "onBackground",
        "text.focus.color": "onBackground",
        "text.press.color": "onSecondaryContainer",
        "text.toggle.color": "onSecondaryContainer",
        "text.disabled.color": "outline",
    }

    for key, var in color_mappings.items():
        val = colors.get(var, "")
        if val.startswith("#"):
            content = _set_ini_key(content, "GeneralColors", key, val)

    # Turing OS / Adwaita-inspired UX metrics
    translucent = _want_translucent(colors, xdg_state_home / "ags")
    general_tweaks = {
        "double_click": "true",
        "toolbutton_style": "1",
        "group_toolbar_buttons": "false",
        "merge_menubar_with_toolbar": "true",
        "toolbar_item_spacing": "4",
        "toolbar_interior_spacing": "6",
        "toolbar_icon_size": "18",
        "small_icon_size": "18",
        "button_icon_size": "18",
        "large_icon_size": "32",
        "layout_spacing": "6",
        "layout_margin": "6",
        "splitter_width": "1",
        "scroll_width": "8",
        "scroll_arrows": "false",
        "transient_scrollbar": "true",
        "scrollbar_in_view": "true",
        "animate_states": "true",
        "no_window_pattern": "true",
        "combo_focus_rect": "false",
        "tree_branch_line": "false",
        "translucent_windows": "true" if translucent else "false",
        "reduce_window_opacity": "8" if translucent else "0",
        "blurring": "true" if translucent else "false",
        "popup_blurring": "true" if translucent else "false",
        "respect_DE": "false",
    }

    for key, val in general_tweaks.items():
        content = _set_ini_key(content, "%General", key, val)

    config_file.write_text(content, encoding="utf-8")

    # Ensure kvantum.kvconfig selects MaterialAdw
    kv_root = xdg_config_home / "Kvantum" / "kvantum.kvconfig"
    kv_root.write_text("[General]\ntheme=MaterialAdw\n", encoding="utf-8")


if __name__ == "__main__":
    main()
