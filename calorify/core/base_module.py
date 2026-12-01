"""
BaseModule — abstract base class that every health module implements.

A module is a self-contained unit: schema + repository + service.
Registering a module with the ``ModuleRegistry`` makes its CRUD
endpoints and schema hints available to the rest of the system.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional, Type

from pydantic import BaseModel

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.base_repository import BaseRepository
from calorify.core.base_service import BaseService
from calorify.core.enums import ModuleName


class BaseModule(ABC):
    """Contract that every CalorifyAI module must satisfy."""

    # ------------------------------------------------------------------
    # Required — subclasses must implement
    # ------------------------------------------------------------------

    @property
    @abstractmethod
    def name(self) -> ModuleName:
        """Machine-readable module identifier (enum member)."""
        ...

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Human-readable module name shown in the UI."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Module description with examples for LLM prompts.

        Should include: what the module tracks, and 2-3 example user
        utterances that would produce events for this module.
        """
        ...

    @property
    @abstractmethod
    def event_schema(self) -> Type[BaseEvent]:
        """The Pydantic model class for this module's events."""
        ...

    @property
    @abstractmethod
    def llm_response_schema(self) -> Type[BaseModel]:
        """Pydantic model for LLM structured output during event extraction.

        This is the extraction-only schema — data fields only, no system
        fields (id, user_id, created_at, etc.). The worker adds system
        fields after extraction.
        """
        ...

    @abstractmethod
    def create_repository(self, db: Any) -> BaseRepository:  # type: ignore[type-arg]
        """Instantiate the module's repository bound to *db*."""
        ...

    @abstractmethod
    def create_service(self, repo: BaseRepository) -> BaseService:  # type: ignore[type-arg]
        """Instantiate the module's service layer wrapping *repo*."""
        ...

    # ------------------------------------------------------------------
    # Optional — override when the module needs persistent memory
    # ------------------------------------------------------------------

    @property
    def memory_schema(self) -> Optional[Type[BaseModuleMemory]]:
        """The Pydantic model class for this module's memory document.

        Return ``None`` (the default) if the module does not maintain memory.
        """
        return None

    # ------------------------------------------------------------------
    # Derived helpers — no need to override
    # ------------------------------------------------------------------

    @property
    def schema_hints(self) -> dict[str, Any]:
        """JSON Schema dict the AI pipeline uses for event extraction."""
        return self.event_schema.model_json_schema()

    @property
    def has_memory(self) -> bool:
        """Whether this module stores a memory document."""
        return self.memory_schema is not None

    def get_default_memory(self, user_id: str) -> Optional[dict[str, Any]]:
        """Build a default memory document dict for a new user.

        Returns ``None`` when the module has no memory schema.
        """
        if self.memory_schema is None:
            return None
        return self.memory_schema(
            user_id=user_id,
            module=self.name,
        ).model_dump()
