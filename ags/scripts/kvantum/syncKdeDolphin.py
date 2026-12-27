"""Synchronize KDE (kdeglobals + TuringMaterial.colors) and Qt6ct with Turing OS Material You."""

from __future__ import annotations

import os
import re
from pathlib import Path


def _parse_scss(path: Path) -> dict[str, str]:
    tokens: dict[str, str] = {}
    if not path.exists():
        return tokens
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"^\$(\w+)\s*:\s*([^;]+);", line.strip())
        if m:
            tokens[m.group(1)] = m.group(2).strip()
    return tokens


def _rgb(hex_color: str, fallback: str = "19,13,15") -> str:
    clean = (hex_color or "").strip().lstrip("#")
    if len(clean) != 6:
        return fallback
    try:
        return f"{int(clean[0:2], 16)},{int(clean[2:4], 16)},{int(clean[4:6], 16)}"
    except ValueError:
        return fallback


def _argb(hex_color: str, alpha: str = "ff", fallback: str = "#ff130d0f") -> str:
    clean = (hex_color or "").strip().lstrip("#")
    if len(clean) != 6:
        return fallback
    return f"#{alpha}{clean.lower()}"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _sync_qt6ct(config_dir: Path, t: dict[str, str], is_dark: bool) -> None:
    icon_theme = "Papirus-Dark" if is_dark else "Papirus-Light"

    bg = t.get("background", "#130D0F")
    surf_lowest = t.get("surfaceContainerLowest", "#000000")
    surf_low = t.get("surfaceContainerLow", "#191114")
    surf = t.get("surfaceContainer", "#20171A")
    surf_high = t.get("surfaceContainerHigh", "#271D20")
    surf_highest = t.get("surfaceContainerHighest", "#2F2227")
    fg = t.get("onBackground", "#F6E0E5")
    fg_var = t.get("onSurfaceVariant", "#B9A6AB")
    outline = t.get("outline", "#827176")
    outline_var = t.get("outlineVariant", "#524449")
    shadow = t.get("shadow", "#000000")
    primary = t.get("primary", "#F1B6CB")
    on_primary = t.get("onPrimary", "#5D3344")
    primary_cont = t.get("primaryContainer", "#724556")
    on_primary_cont = t.get("onPrimaryContainer", "#FFDAE5")
    tertiary = t.get("tertiary", "#F6BA9E")

    # 21 QPalette::ColorRole entries (0..20)
    active = [
        _argb(fg),              # 0  WindowText
        _argb(surf),            # 1  Button
        _argb(surf_highest),    # 2  Light
        _argb(surf_high),       # 3  Midlight
        _argb(surf_lowest),     # 4  Dark
        _argb(outline_var),     # 5  Mid
        _argb(fg),              # 6  Text
        _argb(on_primary_cont), # 7  BrightText
        _argb(fg),              # 8  ButtonText
        _argb(bg),              # 9  Base
        _argb(bg),              # 10 Window
        _argb(shadow),          # 11 Shadow
        _argb(primary),         # 12 Highlight
        _argb(on_primary),      # 13 HighlightedText
        _argb(primary),         # 14 Link
        _argb(tertiary),        # 15 LinkVisited
        _argb(surf_low),        # 16 AlternateBase
        _argb(bg),              # 17 NoRole
        _argb(surf_high),       # 18 ToolTipBase
        _argb(fg),              # 19 ToolTipText
        _argb(fg_var, "88"),    # 20 PlaceholderText
    ]
    disabled = list(active)
    disabled[0] = _argb(outline)
    disabled[6] = _argb(outline)
    disabled[8] = _argb(outline)
    disabled[12] = _argb(surf_high)
    disabled[13] = _argb(outline)

    inactive = list(active)
    inactive[12] = _argb(primary_cont)
    inactive[13] = _argb(on_primary_cont)

    scheme_path = config_dir / "qt6ct" / "colors" / "TuringMaterial.conf"
    scheme_content = (
        "[ColorScheme]\n"
        f"active_colors={', '.join(active)}\n"
        f"disabled_colors={', '.join(disabled)}\n"
        f"inactive_colors={', '.join(inactive)}\n"
    )
    _atomic_write(scheme_path, scheme_content)

    qt6ct_conf = config_dir / "qt6ct" / "qt6ct.conf"
    content = (
        "[Appearance]\n"
        f"color_scheme_path={scheme_path}\n"
        "custom_palette=true\n"
        f"icon_theme={icon_theme}\n"
        "standard_dialogs=xdgdesktopportal\n"
        "style=kvantum\n\n"
        "[Fonts]\n"
        'fixed="Adwaita Mono,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"\n'
        'general="Adwaita Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"\n\n'
        "[Interface]\n"
        "activate_item_on_single_click=2\n"
        "buttonbox_layout=0\n"
        "cursor_flash_time=1000\n"
        "dialog_buttons_have_icons=2\n"
        "double_click_interval=400\n"
        "gui_effects=@Invalid()\n"
        "keyboard_scheme=2\n"
        "menus_have_icons=true\n"
        "show_shortcuts_in_context_menus=true\n"
        "stylesheets=@Invalid()\n"
        "toolbutton_style=0\n"
        "underline_shortcut=1\n"
        "wheel_scroll_lines=3\n"
    )
    _atomic_write(qt6ct_conf, content)


def _render_kde_color_sections(t: dict[str, str], is_dark: bool) -> str:
    bg = _rgb(t.get("background", "#130D0F"))
    surf_low = _rgb(t.get("surfaceContainerLow", "#191114"))
    surf = _rgb(t.get("surfaceContainer", "#20171A"))
    surf_high = _rgb(t.get("surfaceContainerHigh", "#271D20"))
    surf_highest = _rgb(t.get("surfaceContainerHighest", "#2F2227"))
    fg = _rgb(t.get("onBackground", "#F6E0E5"))
    fg_var = _rgb(t.get("onSurfaceVariant", "#B9A6AB"))
    outline = _rgb(t.get("outline", "#827176"))
    primary = _rgb(t.get("primary", "#F1B6CB"))
    on_primary = _rgb(t.get("onPrimary", "#5D3344"))
    primary_cont = _rgb(t.get("primaryContainer", "#724556"))
    on_primary_cont = _rgb(t.get("onPrimaryContainer", "#FFDAE5"))
    tertiary = _rgb(t.get("tertiary", "#F6BA9E"))
    error = _rgb(t.get("error", "#FFB4AB"))
    positive = "125,216,125" if is_dark else "27,122,55"
    neutral = "245,192,122" if is_dark else "176,96,0"

    return f"""[ColorEffects:Disabled]
Color={surf}
ColorAmount=0
ColorEffect=0
ContrastAmount=0.65
ContrastEffect=1
IntensityAmount=0.1
IntensityEffect=2

[ColorEffects:Inactive]
ChangeSelectionColor=true
Color={bg}
ColorAmount=0.025
ColorEffect=2
ContrastAmount=0.1
ContrastEffect=2
Enable=false
IntensityAmount=0
IntensityEffect=0

[Colors:Button]
BackgroundAlternate={surf_high}
BackgroundNormal={surf}
DecorationFocus={primary}
DecorationHover={primary}
ForegroundActive={fg}
ForegroundInactive={outline}
ForegroundLink={primary}
ForegroundNegative={error}
ForegroundNeutral={neutral}
ForegroundNormal={fg}
ForegroundPositive={positive}
ForegroundVisited={tertiary}

[Colors:Complementary]
BackgroundAlternate={bg}
BackgroundNormal={surf_low}
DecorationFocus={primary}
DecorationHover={primary}
ForegroundActive={fg}
ForegroundInactive={outline}
ForegroundLink={primary}
ForegroundNegative={error}
ForegroundNeutral={neutral}
ForegroundNormal={fg_var}
ForegroundPositive={positive}
ForegroundVisited={tertiary}

[Colors:Header]
BackgroundAlternate={surf_low}
BackgroundNormal={bg}
DecorationFocus={primary}
DecorationHover={primary}
ForegroundActive={fg}
ForegroundInactive={outline}
ForegroundLink={primary}
ForegroundNegative={error}
ForegroundNeutral={neutral}
ForegroundNormal={fg}
ForegroundPositive={positive}
ForegroundVisited={tertiary}

[Colors:Header][Inactive]
BackgroundAlternate={bg}
BackgroundNormal={bg}
DecorationFocus={primary}
DecorationHover={primary}
ForegroundActive={fg_var}
ForegroundInactive={outline}
ForegroundLink={primary}
ForegroundNegative={error}
ForegroundNeutral={neutral}
ForegroundNormal={fg_var}
ForegroundPositive={positive}
ForegroundVisited={tertiary}

[Colors:Selection]
BackgroundAlternate={primary_cont}
BackgroundNormal={primary}
DecorationFocus={primary}
DecorationHover={primary}
ForegroundActive={on_primary}
ForegroundInactive={on_primary_cont}
ForegroundLink={on_primary}
ForegroundNegative={error}
ForegroundNeutral={neutral}
ForegroundNormal={on_primary}
ForegroundPositive={positive}
ForegroundVisited={on_primary}

[Colors:Tooltip]
BackgroundAlternate={surf_highest}
BackgroundNormal={surf_high}
DecorationFocus={primary}
DecorationHover={primary}
ForegroundActive={fg}
ForegroundInactive={outline}
ForegroundLink={primary}
ForegroundNegative={error}
ForegroundNeutral={neutral}
ForegroundNormal={fg}
ForegroundPositive={positive}
ForegroundVisited={tertiary}

[Colors:View]
BackgroundAlternate={surf_low}
BackgroundNormal={bg}
DecorationFocus={primary}
DecorationHover={primary}
ForegroundActive={fg}
ForegroundInactive={outline}
ForegroundLink={primary}
ForegroundNegative={error}
ForegroundNeutral={neutral}
ForegroundNormal={fg}
ForegroundPositive={positive}
ForegroundVisited={tertiary}

[Colors:Window]
BackgroundAlternate={surf_low}
BackgroundNormal={bg}
DecorationFocus={primary}
DecorationHover={primary}
ForegroundActive={fg}
ForegroundInactive={outline}
ForegroundLink={primary}
ForegroundNegative={error}
ForegroundNeutral={neutral}
ForegroundNormal={fg}
ForegroundPositive={positive}
ForegroundVisited={tertiary}
"""


def _sync_kde(config_dir: Path, data_dir: Path, t: dict[str, str], is_dark: bool) -> None:
    bg = _rgb(t.get("background", "#130D0F"))
    surf = _rgb(t.get("surfaceContainer", "#20171A"))
    fg = _rgb(t.get("onBackground", "#F6E0E5"))
    fg_var = _rgb(t.get("onSurfaceVariant", "#B9A6AB"))
    primary = _rgb(t.get("primary", "#F1B6CB"))

    icon_theme = "Papirus-Dark" if is_dark else "Papirus-Light"
    color_sections = _render_kde_color_sections(t, is_dark)

    # 1. Standalone KColorScheme file so Dolphin & KDE apps can load "TuringMaterial" directly
    scheme_file = data_dir / "color-schemes" / "TuringMaterial.colors"
    scheme_content = (
        color_sections
        + "\n[General]\n"
        "ColorScheme=TuringMaterial\n"
        "Name=Turing Material\n"
        "shadeSortColumn=true\n\n"
        "[KDE]\n"
        "contrast=4\n\n"
        "[WM]\n"
        f"activeBackground={surf}\n"
        f"activeBlend={fg}\n"
        f"activeForeground={fg}\n"
        f"inactiveBackground={bg}\n"
        f"inactiveBlend={fg_var}\n"
        f"inactiveForeground={fg_var}\n"
    )
    _atomic_write(scheme_file, scheme_content)

    # 2. Global ~/.config/kdeglobals (decimal R,G,B colors + Adwaita Sans/Mono + Papirus + kvantum)
    kdeglobals_content = (
        color_sections
        + f"""
[General]
ColorScheme=TuringMaterial
LastUsedCustomAccentColor={primary}
TerminalApplication=kitty -1
XftHintStyle=hintslight
XftSubPixel=none
fixed=Adwaita Mono,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1
font=Adwaita Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1
menuFont=Adwaita Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1
smallestReadableFont=Adwaita Sans,9,-1,5,400,0,0,0,0,0,0,0,0,0,0,1
toolBarFont=Adwaita Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1

[Icons]
Theme={icon_theme}

[KDE]
AnimationDurationFactor=0.85
ScrollbarLeftClickNavigatesByPage=false
ShowDeleteCommand=true
SingleClick=false
contrast=4
widgetStyle=kvantum

[KFileDialog Settings]
Allow Expansion=false
Automatically select filename extension=true
Breadcrumb Navigation=true
Decoration position=2
LocationCombo Completionmode=5
PathCombo Completionmode=5
Show Bookmarks=false
Show Full Path=false
Show Inline Previews=true
Show Preview=false
Show Speedbar=true
Show hidden files=false
Sort by=Name
Sort directories first=true
Sort hidden files last=false
Sort reversed=false
Speedbar Width=176
View Style=Simple

[Sounds]
Theme=freedesktop

[WM]
activeBackground={surf}
activeBlend={fg}
activeFont=Adwaita Sans,10,-1,5,500,0,0,0,0,0,0,0,0,0,0,1
activeForeground={fg}
inactiveBackground={bg}
inactiveBlend={fg_var}
inactiveForeground={fg_var}
"""
    )
    _atomic_write(config_dir / "kdeglobals", kdeglobals_content)


def main() -> None:
    xdg_config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    xdg_data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    xdg_state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    xdg_cache_home = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))

    scss_file = xdg_state_home / "ags" / "scss" / "_material.scss"
    if not scss_file.exists():
        scss_file = xdg_cache_home / "ags" / "user" / "generated" / "material_colors.scss"

    tokens = _parse_scss(scss_file)
    is_dark = str(tokens.get("darkmode", "true")).lower() != "false"

    _sync_qt6ct(xdg_config_home, tokens, is_dark)
    _sync_kde(xdg_config_home, xdg_data_home, tokens, is_dark)


if __name__ == "__main__":
    main()
