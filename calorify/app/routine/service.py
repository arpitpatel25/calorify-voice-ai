"""
RoutineService — business logic for workout routine CRUD.

Handles creation, updates, duplication, archiving, and validation.
Does NOT handle workout session integration — that lives in the
voice pipeline and session layer.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.core.exceptions import NotFoundError, ValidationError
from calorify.app.routine.repository import RoutineRepository
from calorify.app.routine.schema import (
    Routine,
    RoutineBlock,
    RoutineStep,
)

logger = logging.getLogger(__name__)


class RoutineService:
    """Manages workout routine lifecycle."""

    def __init__(self, db: Database) -> None:
        self.repo = RoutineRepository(db)

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    def create_routine(
        self,
        *,
        user_id: str,
        name: str,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        blocks: Optional[list[dict[str, Any]]] = None,
    ) -> str:
        """Create a new routine.

        Args:
            user_id: The routine owner.
            name: Routine name (required, non-empty).
            description: Optional description.
            tags: Optional list of tags.
            blocks: Optional list of block dicts. Each block has ``name``,
                ``order``, and ``steps`` (list of step dicts).

        Returns:
            The string ID of the newly created routine.
        """
        # Validate
        name = name.strip()
        if not name:
            raise ValidationError("Routine name cannot be empty")

        # Build blocks from input
        routine_blocks = self._build_blocks(blocks) if blocks else []

        routine = Routine(
            user_id=user_id,
            name=name,
            description=description,
            tags=tags or [],
            blocks=routine_blocks,
        )

        routine_id = self.repo.create(routine)
        logger.info(
            "Created routine '%s' (%s) for user %s with %d blocks, %d steps",
            name,
            routine_id,
            user_id,
            len(routine_blocks),
            routine.total_steps,
        )
        return routine_id

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_routine(self, routine_id: str) -> Routine:
        """Fetch a routine by ID. Raises NotFoundError if not found."""
        routine = self.repo.get_by_id(routine_id)
        if routine is None:
            raise NotFoundError(entity="Routine", entity_id=routine_id)
        return routine

    def list_routines(
        self,
        user_id: str,
        *,
        include_archived: bool = False,
        tag: Optional[str] = None,
        limit: int = 50,
        skip: int = 0,
    ) -> list[Routine]:
        """List routines for a user."""
        return self.repo.get_by_user(
            user_id,
            include_archived=include_archived,
            tag=tag,
            limit=limit,
            skip=skip,
        )

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update_routine(
        self,
        routine_id: str,
        *,
        user_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[list[str]] = None,
        blocks: Optional[list[dict[str, Any]]] = None,
    ) -> Routine:
        """Update a routine (full replacement of provided fields).

        Only fields that are explicitly passed are updated.  Blocks are
        replaced entirely if provided (not merged).

        Args:
            routine_id: The routine to update.
            user_id: The authenticated user (for ownership check).
            name: New name (optional).
            description: New description (optional).
            tags: New tags (optional, replaces all).
            blocks: New blocks (optional, replaces all).

        Returns:
            The updated Routine.
        """
        routine = self._get_owned_routine(routine_id, user_id)

        if name is not None:
            name = name.strip()
            if not name:
                raise ValidationError("Routine name cannot be empty")
            routine.name = name

        if description is not None:
            routine.description = description

        if tags is not None:
            routine.tags = tags

        if blocks is not None:
            routine.blocks = self._build_blocks(blocks)

        routine.updated_at = datetime.now(timezone.utc)

        self.repo.replace(routine_id, routine)
        logger.info("Updated routine '%s' (%s)", routine.name, routine_id)
        return routine

    # ------------------------------------------------------------------
    # Duplicate
    # ------------------------------------------------------------------

    def duplicate_routine(
        self,
        routine_id: str,
        *,
        user_id: str,
        new_name: Optional[str] = None,
    ) -> str:
        """Create a copy of an existing routine.

        Generates new step_ids so the copy is fully independent.
        Resets usage stats (times_completed, last_used_at).
        Clears PRs on the copy (they belong to the original exercise context).

        Returns:
            The string ID of the new routine.
        """
        source = self._get_owned_routine(routine_id, user_id)

        # Deep copy blocks with new step_ids and cleared PRs
        new_blocks: list[RoutineBlock] = []
        for block in source.blocks:
            new_steps = [
                RoutineStep(
                    step_id=str(uuid.uuid4())[:8],
                    exercise_name=step.exercise_name,
                    order=step.order,
                    sets=step.sets,
                    reps=step.reps,
                    weight=step.weight,
                    duration=step.duration,
                    distance=step.distance,
                    pace=step.pace,
                    rest_between_sets=step.rest_between_sets,
                    rest_after_exercise=step.rest_after_exercise,
                    intensity=step.intensity,
                    notes=step.notes,
                    superset_group=step.superset_group,
                    pr=None,  # PRs not copied
                )
                for step in block.steps
            ]
            new_blocks.append(
                RoutineBlock(name=block.name, order=block.order, steps=new_steps)
            )

        copy = Routine(
            user_id=user_id,
            name=new_name or f"{source.name} (copy)",
            description=source.description,
            tags=list(source.tags),
            blocks=new_blocks,
        )

        copy_id = self.repo.create(copy)
        logger.info(
            "Duplicated routine '%s' (%s) → '%s' (%s)",
            source.name,
            routine_id,
            copy.name,
            copy_id,
        )
        return copy_id

    # ------------------------------------------------------------------
    # Archive / delete
    # ------------------------------------------------------------------

    def archive_routine(self, routine_id: str, *, user_id: str) -> bool:
        """Soft-delete a routine (set is_archived=True)."""
        self._get_owned_routine(routine_id, user_id)
        return self.repo.archive(routine_id)

    def unarchive_routine(self, routine_id: str, *, user_id: str) -> bool:
        """Restore an archived routine."""
        self._get_owned_routine(routine_id, user_id)
        return self.repo.unarchive(routine_id)

    # ------------------------------------------------------------------
    # Usage tracking
    # ------------------------------------------------------------------

    def record_completion(self, routine_id: str) -> bool:
        """Record that a routine was completed (called at session end)."""
        return self.repo.record_usage(routine_id)

    # ------------------------------------------------------------------
    # PR management
    # ------------------------------------------------------------------

    def update_step_pr(
        self,
        routine_id: str,
        step_id: str,
        pr_data: dict[str, Any],
    ) -> bool:
        """Update the personal record on a specific step."""
        return self.repo.update_step_pr(routine_id, step_id, pr_data)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_owned_routine(self, routine_id: str, user_id: str) -> Routine:
        """Fetch a routine and verify ownership."""
        routine = self.repo.get_by_id(routine_id)
        if routine is None:
            raise NotFoundError(entity="Routine", entity_id=routine_id)
        if routine.user_id != user_id:
            raise NotFoundError(entity="Routine", entity_id=routine_id)
        return routine

    def _build_blocks(
        self, blocks_data: list[dict[str, Any]]
    ) -> list[RoutineBlock]:
        """Convert raw block dicts into validated RoutineBlock models.

        Auto-generates ``step_id`` if not provided.
        """
        result: list[RoutineBlock] = []
        for i, block_data in enumerate(blocks_data):
            steps_data = block_data.get("steps", [])
            steps: list[RoutineStep] = []
            for j, step_data in enumerate(steps_data):
                if "step_id" not in step_data or not step_data["step_id"]:
                    step_data["step_id"] = str(uuid.uuid4())[:8]
                if "order" not in step_data:
                    step_data["order"] = j
                steps.append(RoutineStep.model_validate(step_data))

            result.append(
                RoutineBlock(
                    name=block_data.get("name", "Main"),
                    order=block_data.get("order", i),
                    steps=steps,
                )
            )
        return result
