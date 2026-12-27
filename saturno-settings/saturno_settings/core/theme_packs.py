"""Declarative community theme pack loader for Turing OS (`.turing-theme` / folder).

Supports pure CSS + `@keyframes` animation injection for both AGS (GTK3) and
Saturno Settings (GTK4) using Material You token substitution (`{{ $primary }}`),
with zero executable code allowed inside packs.
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

THEMES_DIR = Path.home() / ".local" / "share" / "turing" / "themes"
BUILTIN_STYLE_IDS = frozenset({"default", "sekaipop"})
PACK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
ALLOWED_EXTENSIONS = frozenset({".json", ".css", ".png", ".jpg", ".jpeg", ".webp"})
MAX_CSS_BYTES = 512 * 1024
MAX_ZIP_BYTES = 25 * 1024 * 1024
_TOKEN_RE = re.compile(r"\{\{\s*\$?([A-Za-z0-9_]+)\s*\}\}")


@dataclass(frozen=True)
class ThemePack:
    """Validated metadata and asset paths for an installed Turing theme pack."""

    id: str
    name: str
    author: str
    version: str
    description: str
    path: Path
    ags_css: Path | None = None
    saturno_css: Path | None = None
    wallpaper: Path | None = None
    preview: Path | None = None
    disable_glass: bool = False
    has_animations: bool = False


def is_valid_pack_id(pack_id: str | None) -> bool:
    """Return True if `pack_id` is a safe lowercase slug."""
    if not pack_id:
        return False
    return bool(PACK_ID_RE.match(pack_id))


def _resolve_safe_asset(base: Path, rel: Any, exts: frozenset[str]) -> Path | None:
    if not isinstance(rel, str) or not rel.strip():
        return None
    candidate = (base / rel).resolve()
    try:
        candidate.relative_to(base.resolve())
    except ValueError:
        return None
    if candidate.suffix.lower() not in exts or not candidate.is_file():
        return None
    return candidate


def _file_has_keyframes(css_path: Path | None) -> bool:
    if css_path is None or not css_path.is_file():
        return False
    try:
        if css_path.stat().st_size > MAX_CSS_BYTES:
            return False
        txt = css_path.read_text(encoding="utf-8", errors="ignore")
        return "@keyframes" in txt
    except OSError:
        return False


def _load_pack_dir(pack_dir: Path) -> ThemePack | None:
    manifest_path = pack_dir / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None

    pack_id = str(raw.get("id") or pack_dir.name).strip().lower()
    if not is_valid_pack_id(pack_id) or pack_id in BUILTIN_STYLE_IDS:
        return None

    ags_css = _resolve_safe_asset(pack_dir, raw.get("ags_css", "ags.css"), frozenset({".css"}))
    saturno_css = _resolve_safe_asset(pack_dir, raw.get("saturno_css", "saturno.css"), frozenset({".css"}))
    wallpaper = _resolve_safe_asset(pack_dir, raw.get("wallpaper"), frozenset({".png", ".jpg", ".jpeg", ".webp"}))
    preview = _resolve_safe_asset(pack_dir, raw.get("preview"), frozenset({".png", ".jpg", ".jpeg", ".webp"}))

    for css_f in (ags_css, saturno_css):
        if css_f is not None and css_f.stat().st_size > MAX_CSS_BYTES:
            return None

    has_anim = bool(raw.get("has_animations")) or _file_has_keyframes(ags_css) or _file_has_keyframes(saturno_css)
    return ThemePack(
        id=pack_id,
        name=str(raw.get("name") or pack_id).strip()[:60],
        author=str(raw.get("author") or "Comunidad").strip()[:48],
        version=str(raw.get("version") or "1.0.0").strip()[:20],
        description=str(raw.get("description") or "").strip()[:160],
        path=pack_dir.resolve(),
        ags_css=ags_css,
        saturno_css=saturno_css,
        wallpaper=wallpaper,
        preview=preview,
        disable_glass=bool(raw.get("disable_glass", False)),
        has_animations=has_anim,
    )


def list_installed_packs(themes_dir: Path = THEMES_DIR) -> list[ThemePack]:
    """Return all valid declarative theme packs installed in `themes_dir`."""
    if not themes_dir.is_dir():
        return []
    packs: list[ThemePack] = []
    for entry in sorted(themes_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        pack = _load_pack_dir(entry)
        if pack is not None:
            packs.append(pack)
    return packs


def get_theme_pack(pack_id: str | None, themes_dir: Path = THEMES_DIR) -> ThemePack | None:
    """Look up a single installed theme pack by its validated slug ID."""
    clean = str(pack_id or "").strip().lower()
    if not is_valid_pack_id(clean) or clean in BUILTIN_STYLE_IDS:
        return None
    direct = themes_dir / clean
    if direct.is_dir():
        pack = _load_pack_dir(direct)
        if pack is not None and pack.id == clean:
            return pack
    for pack in list_installed_packs(themes_dir):
        if pack.id == clean:
            return pack
    return None


def render_pack_css(css_path: Path | None, tokens: dict[str, str]) -> str:
    """Read a pack CSS file and substitute `{{ $token }}` placeholders with Material You values."""
    if css_path is None or not css_path.is_file():
        return ""
    try:
        if css_path.stat().st_size > MAX_CSS_BYTES:
            return ""
        raw = css_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in tokens:
            return str(tokens[key])
        return match.group(0)

    return _TOKEN_RE.sub(_replace, raw)


def install_theme_pack(source: Path, themes_dir: Path = THEMES_DIR) -> ThemePack:
    """Install a declarative theme pack from a folder or `.zip`/`.turing-theme` archive."""
    src = Path(source).expanduser().resolve()
    themes_dir.mkdir(parents=True, exist_ok=True)

    if src.is_dir():
        pack = _load_pack_dir(src)
        if pack is None:
            raise ValueError("La carpeta no contiene un manifest.json válido para Turing OS.")
        dest = themes_dir / pack.id
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, ignore=lambda _d, names: [n for n in names if Path(n).suffix.lower() not in ALLOWED_EXTENSIONS and not (Path(_d) / n).is_dir()])
        installed = _load_pack_dir(dest)
        if installed is None:
            shutil.rmtree(dest, ignore_errors=True)
            raise ValueError("No se pudo validar el tema tras copiarlo.")
        return installed

    if not src.is_file() or src.suffix.lower() not in (".zip", ".turing-theme"):
        raise ValueError("Formato no soportado: usa una carpeta, .zip o .turing-theme.")
    if src.stat().st_size > MAX_ZIP_BYTES:
        raise ValueError("El paquete supera el tamaño máximo permitido (25 MB).")

    import tempfile

    with tempfile.TemporaryDirectory(prefix="turing-theme-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        total_unpacked = 0
        with zipfile.ZipFile(src, "r") as zf:
            for info in zf.infolist():
                member = Path(info.filename)
                if member.is_absolute() or ".." in member.parts:
                    raise ValueError(f"Ruta insegura en el paquete: {info.filename}")
                if info.is_dir():
                    continue
                if member.suffix.lower() not in ALLOWED_EXTENSIONS:
                    raise ValueError(f"Archivo no permitido en un tema (solo declarativos): {info.filename}")
                total_unpacked += info.file_size
                if total_unpacked > MAX_ZIP_BYTES:
                    raise ValueError("El contenido descomprimido supera los 25 MB.")
                target = (tmp_path / member).resolve()
                target.relative_to(tmp_path.resolve())
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as rfp, open(target, "wb") as wfp:
                    shutil.copyfileobj(rfp, wfp)

        # Support manifest at zip root OR inside one top-level folder
        candidate_dir = tmp_path if (tmp_path / "manifest.json").is_file() else None
        if candidate_dir is None:
            subdirs = [p for p in tmp_path.iterdir() if p.is_dir() and (p / "manifest.json").is_file()]
            if len(subdirs) == 1:
                candidate_dir = subdirs[0]
        if candidate_dir is None:
            raise ValueError("El archivo no contiene un manifest.json en la raíz.")

        pack = _load_pack_dir(candidate_dir)
        if pack is None:
            raise ValueError("manifest.json inválido en el paquete.")
        dest = themes_dir / pack.id
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(candidate_dir, dest)
        installed = _load_pack_dir(dest)
        if installed is None:
            shutil.rmtree(dest, ignore_errors=True)
            raise ValueError("El paquete instalado no pasó la validación.")
        return installed


def uninstall_theme_pack(pack_id: str, themes_dir: Path = THEMES_DIR) -> bool:
    """Safely remove an installed community theme pack inside `themes_dir`."""
    clean = str(pack_id or "").strip().lower()
    if not is_valid_pack_id(clean) or clean in BUILTIN_STYLE_IDS:
        return False
    target = (themes_dir / clean).resolve()
    try:
        target.relative_to(themes_dir.resolve())
    except ValueError:
        return False
    if not target.is_dir():
        return False
    shutil.rmtree(target)
    return True
