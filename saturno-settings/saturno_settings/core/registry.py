"""Module registry, alias resolution, and accent-insensitive global search."""

from __future__ import annotations

import unicodedata
from typing import Callable

from .module_base import SECTION_ORDER, SearchEntry, SettingsModule


def _normalize_text(text: str) -> str:
    """Lowercase and strip diacritics for forgiving Spanish/English search."""
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower().strip()


class ModuleRegistry:
    """Central OOP registry mapping IDs & CLI aliases to SettingsModule instances."""

    def __init__(self) -> None:
        self._factories: dict[str, Callable[[], SettingsModule]] = {}
        self._instances: dict[str, SettingsModule] = {}
        self._aliases: dict[str, str] = {}

    def register(self, factory: Callable[[], SettingsModule]) -> SettingsModule:
        """Register a SettingsModule class/factory and index its aliases."""
        instance = factory()
        mod_id = instance.meta.id.lower()
        self._factories[mod_id] = factory
        self._instances[mod_id] = instance
        self._aliases[mod_id] = mod_id
        for alias in instance.meta.aliases:
            clean = alias.lower().lstrip("-")
            self._aliases[clean] = mod_id
            if "-" in clean:
                self._aliases[clean.replace("-", "_")] = mod_id
            if "_" in clean:
                self._aliases[clean.replace("_", "-")] = mod_id
        if "_" in mod_id:
            self._aliases[mod_id.replace("_", "-")] = mod_id
        return instance

    def resolve(self, name: str | None) -> SettingsModule | None:
        """Resolve canonical ID or CLI alias to a SettingsModule instance."""
        if not name:
            return None
        key = name.strip().lower().lstrip("-")
        mod_id = self._aliases.get(key) or self._aliases.get(key.replace("-", "_"))
        if not mod_id:
            return None
        return self._instances.get(mod_id)

    def create_fresh(self, name: str | None) -> SettingsModule | None:
        """Instantiate a fresh SettingsModule (useful for standalone windows)."""
        mod = self.resolve(name)
        if mod is None:
            return None
        factory = self._factories.get(mod.meta.id.lower())
        return factory() if factory else mod

    def list_modules(self, include_unavailable: bool = False) -> list[SettingsModule]:
        """Return registered modules supported on this machine, sorted by section and order."""
        mods = [
            m for m in self._instances.values()
            if include_unavailable or m.is_available()
        ]
        return sorted(
            mods,
            key=lambda m: (SECTION_ORDER.get(m.meta.section, 99), m.meta.order, m.meta.title),
        )

    def all_cli_names(self) -> list[str]:
        """Return sorted unique CLI names and aliases."""
        return sorted(self._aliases.keys())

    def search(self, query: str) -> list[SearchEntry]:
        """Search across module titles, subtitles, keywords, and entries."""
        norm_q = _normalize_text(query)
        if not norm_q:
            return []

        tokens = [t for t in norm_q.split() if t]
        scored: list[tuple[int, SearchEntry]] = []

        for mod in self.list_modules():
            mod_haystack = _normalize_text(
                f"{mod.meta.title} {mod.meta.subtitle_default} {' '.join(mod.meta.aliases)}"
            )
            if all(t in mod_haystack for t in tokens):
                score = 100 if _normalize_text(mod.meta.title).startswith(norm_q) else 70
                scored.append(
                    (
                        score,
                        SearchEntry(
                            module_id=mod.meta.id,
                            title=mod.meta.title,
                            subtitle=mod.get_live_summary(),
                            keywords=mod.meta.aliases,
                            icon_name=mod.meta.icon_name,
                        ),
                    )
                )

            for entry in mod.get_search_entries():
                haystack = _normalize_text(
                    f"{entry.title} {entry.subtitle} {' '.join(entry.keywords)} {mod.meta.title}"
                )
                if all(t in haystack for t in tokens):
                    score = 90 if _normalize_text(entry.title).startswith(norm_q) else 50
                    if entry.is_coming_soon:
                        score -= 10
                    scored.append((score, entry))

        scored.sort(key=lambda item: (-item[0], item[1].title))
        # Deduplicate by (module_id, title)
        seen: set[tuple[str, str]] = set()
        results: list[SearchEntry] = []
        for _, entry in scored:
            k = (entry.module_id, entry.title)
            if k not in seen:
                seen.add(k)
                results.append(entry)
        return results
