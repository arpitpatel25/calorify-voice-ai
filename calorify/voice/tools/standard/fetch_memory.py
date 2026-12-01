"""
fetch_memory — retrieves a module's memory document (baselines, templates, notes).

Used when the user asks about habits, patterns, or preferences:
    "What's my usual bedtime?"
    "Do I normally take creatine?"
    "What are my training goals?"
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import WorkoutState
from calorify.voice.tools.executor import register_tool

logger = logging.getLogger(__name__)

# Module name → memory collection name (PascalCase + "Memory")
_MEMORY_COLLECTIONS: dict[str, str] = {
    "nutrition": "NutritionMemory",
    "supplements": "SupplementsMemory",
    "caffeine": "CaffeineMemory",
    "alcohol": "AlcoholMemory",
    "training": "TrainingMemory",
    "competition": "CompetitionMemory",
    "sleep": "SleepMemory",
    "recovery": "RecoveryMemory",
    "energy": "EnergyMemory",
    "mental_state": "MentalStateMemory",
    "menstrual_cycle": "MenstrualCycleMemory",
    "illness": "IllnessMemory",
    "injury": "InjuryMemory",
    "contextual": "ContextualMemory",
    "body_composition": "BodyCompositionMemory",
    "hunger_satiety": "HungerSatietyMemory",
}


def handle_fetch_memory(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Fetch a module's memory document for the user."""
    module = params.get("module", "")

    if module not in _MEMORY_COLLECTIONS:
        return {
            "error": f"Unknown module: '{module}'. "
                     f"Available: {', '.join(sorted(_MEMORY_COLLECTIONS))}",
            "is_error": True,
        }

    collection_name = _MEMORY_COLLECTIONS[module]

    try:
        doc = db[collection_name].find_one(
            {"user_id": user_id},
            {"_id": 0},  # Exclude ObjectId from response
        )
    except Exception:
        logger.exception("Failed to fetch memory for module=%s", module)
        return {"error": "Failed to fetch memory data.", "is_error": True}

    if doc is None:
        return {"module": module, "data": None, "message": "No memory found for this module."}

    return {"module": module, "data": doc}


register_tool("fetch_memory", handle_fetch_memory)
