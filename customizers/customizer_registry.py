"""Public entry point of the customizer registry (re-exports from customizers.registry).

Adding a customizer = drop a *_customizer.py file in this package that calls registry.register(...).
"""
from customizers.registry import (CustomizerRegistry, UnsupportedLayoutError, discover_customizers, registry,  # noqa: F401
                                  select_customizer)

discover_customizers()
