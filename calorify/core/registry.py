"""
ModuleRegistry — singleton catalogue of all registered health modules.

Modules register themselves at import time (in their ``__init__.py``).
The registry is the single source of truth that the router factory,
AI pipeline, and post-processing steps query.
"""

from __future__ import annotations

import logging
from typing import Any

from calorify.core.base_module import BaseModule
from calorify.core.enums import ModuleName
from calorify.core.exceptions import DuplicateError, NotFoundError

logger = logging.getLogger(__name__)


class ModuleRegistry:
    """Thread-safe registry mapping ``ModuleName`` to ``BaseModule`` instances."""

    def __init__(self) -> None:
        self._modules: dict[ModuleName, BaseModule] = {}

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, module: BaseModule) -> None:
        """Register a module. Raises ``DuplicateError`` on repeated registration."""
        name = module.name
        if name in self._modules:
            raise DuplicateError(
                entity="Module",
                identifier=name.value,
            )
        self._modules[name] = module
        logger.info(
            "Registered module '%s' (%s)",
            name.value,
            module.display_name,
        )

    # ------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------

    def get(self, name: ModuleName | str) -> BaseModule:
        """Retrieve a module by name. Raises ``NotFoundError`` if missing."""
        if isinstance(name, str):
            try:
                name = ModuleName(name)
            except ValueError:
                raise NotFoundError(
                    entity="Module",
                    entity_id=name,
                )

        module = self._modules.get(name)
        if module is None:
            raise NotFoundError(
                entity="Module",
                entity_id=name.value,
            )
        return module

    def get_all(self) -> list[BaseModule]:
        """Return all registered modules in registration order."""
        return list(self._modules.values())

    def get_with_memory(self) -> list[BaseModule]:
        """Return only modules that maintain a memory document."""
        return [m for m in self._modules.values() if m.has_memory]

    # ------------------------------------------------------------------
    # Schema hints for the AI pipeline
    # ------------------------------------------------------------------

    def get_all_schema_hints(self) -> dict[str, dict[str, Any]]:
        """Return ``{module_name: json_schema}`` for every registered module."""
        return {m.name.value: m.schema_hints for m in self._modules.values()}

    def get_all_descriptions(self) -> dict[str, str]:
        """Return ``{module_name: description_with_examples}`` for prompt building."""
        return {m.name.value: m.description for m in self._modules.values()}

    def get_all_llm_response_schemas(self) -> dict[str, type]:
        """Return ``{module_name: llm_response_pydantic_class}`` for extraction."""
        return {m.name.value: m.llm_response_schema for m in self._modules.values()}


# Module-level singleton — importable as ``from calorify.core.registry import registry``
registry = ModuleRegistry()
