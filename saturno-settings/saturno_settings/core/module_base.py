"""Abstract base classes and metadata contracts for Saturno Settings modules."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gi.repository import Adw


SECTION_TITLES: dict[str, str] = {
    "conectividad": "Conectividad y dispositivos",
    "hardware": "Pantalla, sonido y energía",
    "escritorio": "Escritorio y apariencia",
    "privacidad": "Aplicaciones y privacidad",
    "sistema": "Sistema",
}

SECTION_ORDER: dict[str, int] = {
    "conectividad": 1,
    "hardware": 2,
    "escritorio": 3,
    "privacidad": 4,
    "sistema": 5,
}


@dataclass(frozen=True)
class ModuleMeta:
    """Declarative metadata for a standalone/embeddable Settings module."""

    id: str
    title: str
    subtitle_default: str
    icon_name: str
    badge_style: str = "primary"
    aliases: tuple[str, ...] = field(default_factory=tuple)
    section: str = "sistema"
    order: int = 100


@dataclass(frozen=True)
class SearchEntry:
    """Searchable setting item belonging to a module."""

    module_id: str
    title: str
    subtitle: str
    keywords: tuple[str, ...] = field(default_factory=tuple)
    icon_name: str = "preferences-system-symbolic"
    is_coming_soon: bool = False


class SettingsModule(ABC):
    """Base OOP contract for all Settings modules.

    Every module can be embedded inside the Android-style main window
    AND invoked directly in a standalone popup window with zero intermediaries.
    """

    meta: ModuleMeta

    def __init__(self) -> None:
        self._page: Adw.PreferencesPage | None = None
        self._compact_page: Adw.PreferencesPage | None = None
        self._summary_listeners: list = []

    @abstractmethod
    def build_page(self) -> Adw.PreferencesPage:
        """Build and return the Adw.PreferencesPage for this module."""

    def get_page(self) -> Adw.PreferencesPage:
        """Return cached page or build it on first access."""
        if self._page is None:
            self._page = self.build_page()
        return self._page

    def build_compact_page(self) -> Adw.PreferencesPage:
        """Build a simplified page for the Control Center shade (defaults to full page)."""
        return self.get_page()

    def get_compact_page(self) -> Adw.PreferencesPage:
        """Return cached compact page or build it on first access."""
        if self._compact_page is None:
            self._compact_page = self.build_compact_page()
        return self._compact_page

    def reset_page(self) -> None:
        """Drop cached pages so next access rebuilds them cleanly."""
        self._page = None
        self._compact_page = None

    def refresh(self) -> None:
        """Reload live state from underlying system backends (optional override)."""

    def is_available(self) -> bool:
        """Return True if this module is supported on the current machine."""
        return True

    def get_live_summary(self) -> str:
        """Return live Android-style subtitle for category rows."""
        return self.meta.subtitle_default

    def get_search_entries(self) -> list[SearchEntry]:
        """Return searchable entries inside this module."""
        return [
            SearchEntry(
                module_id=self.meta.id,
                title=self.meta.title,
                subtitle=self.meta.subtitle_default,
                keywords=self.meta.aliases,
                icon_name=self.meta.icon_name,
            )
        ]

    def on_activated(self) -> None:
        """Lifecycle hook called when the module becomes visible."""
        self.refresh()

    def on_deactivated(self) -> None:
        """Lifecycle hook called when switching away from the module."""
