"""Registry implementation (kept separate from customizer modules to avoid circular imports)."""
from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass, field
from typing import Optional

from config.logging_config import get_logger

log = get_logger(__name__)


class UnsupportedLayoutError(Exception):
    """The resume layout cannot be parsed by any registered customizer."""


@dataclass
class _Entry:
    key: str
    cls: type
    candidate_ids: tuple = ()
    template_ids: tuple = ()


class CustomizerRegistry:
    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}

    def register(self, key: str, cls: type, candidate_ids: tuple = (), template_ids: tuple = ()) -> None:
        self._entries[key] = _Entry(key, cls, tuple(candidate_ids), tuple(template_ids))
        log.debug("Registered customizer %s", key)

    def unregister(self, key: str) -> None:
        self._entries.pop(key, None)

    def keys(self) -> list[str]:
        return list(self._entries)

    def get(self, key: str):
        e = self._entries.get(key)
        return e.cls() if e else None

    def map_candidate(self, candidate_id: str, key: str) -> None:
        e = self._entries[key]
        e.candidate_ids = tuple(set(e.candidate_ids) | {candidate_id})

    def select(self, candidate_id: Optional[str] = None, customizer_key: str = "auto", template_id: str = "",
               document=None):
        """Return (customizer_instance, reason). Order: explicit key -> candidate mapping -> template id ->
        structure detection -> default. Always logs the choice."""
        reason = ""
        chosen = None
        if customizer_key and customizer_key != "auto":
            chosen = self.get(customizer_key)
            reason = f"explicit customizer '{customizer_key}'" if chosen else ""
            if not chosen:
                log.warning("Configured customizer '%s' is not registered; falling back to auto-selection", customizer_key)
        if chosen is None and candidate_id:
            for e in self._entries.values():
                if candidate_id in e.candidate_ids:
                    chosen, reason = e.cls(), f"candidate mapping -> {e.key}"
                    break
        if chosen is None and template_id:
            for e in self._entries.values():
                if template_id in e.template_ids:
                    chosen, reason = e.cls(), f"template id '{template_id}' -> {e.key}"
                    break
        if chosen is None and document is not None:
            best, best_score = None, 0.0
            for e in self._entries.values():
                if e.key == "default":
                    continue
                try:
                    score = e.cls.detect_score(document)
                except Exception as exc:  # noqa: BLE001 - a buggy plugin must not break selection
                    log.warning("detect_score failed for %s: %s", e.key, exc)
                    continue
                if score > best_score:
                    best, best_score = e, score
            if best is not None and best_score >= 0.6:
                chosen, reason = best.cls(), f"structure detection -> {best.key} (score {best_score:.2f})"
        if chosen is None:
            chosen, reason = self.get("default"), "fallback to default customizer"
            if chosen is None:
                raise UnsupportedLayoutError("No default customizer registered")
        log.info("Resume customizer selected: %s (%s)", chosen.key, reason)
        return chosen, reason


registry = CustomizerRegistry()


def discover_customizers() -> list[str]:
    """Import every *_customizer module in this package so each can self-register."""
    import customizers
    loaded = []
    for mod in pkgutil.iter_modules(customizers.__path__):
        if mod.name.endswith("_customizer"):
            try:
                importlib.import_module(f"customizers.{mod.name}")
                loaded.append(mod.name)
            except Exception as exc:  # noqa: BLE001
                log.error("Failed to load customizer module %s: %s", mod.name, exc)
    return loaded


def select_customizer(**kwargs):
    discover_customizers()
    return registry.select(**kwargs)
