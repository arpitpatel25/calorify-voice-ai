"""
Pattern Discovery Worker — SQS-triggered Lambda handler.

Implements the 5-step pipeline from ``11_FLOW_PATTERN_DISCOVERY.md``:
    Step 1: Data Gathering (last 8 days of events across all 17 collections)
    Step 2: LLM Pattern Analysis
    Step 3: Deduplication against existing patterns
    Step 4: Validation (minimum evidence thresholds)
    Step 5: Insert new patterns into Pattern collection

Triggered by messages on ``calorify-patterns-{stage}.fifo``.
Each message contains one ``user_id`` — one user processed per invocation.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from bson import ObjectId

from calorify.core.database import get_db
from calorify.core.enums import PatternConfidence, PatternState, PatternType
from calorify.core.llm import get_llm_provider
from calorify.core.utils import utcnow
from calorify.app.patterns.repository import PatternRepository
from calorify.app.patterns.schema import Pattern
from calorify.workers.prompts.pattern_discovery import (
    DedupResponse,
    PatternDiscoveryResponse,
    build_dedup_similarity_messages,
    build_pattern_analysis_messages,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Minimum evidence thresholds (11_FLOW_PATTERN_DISCOVERY.md — Step 4)
# ---------------------------------------------------------------------------

MINIMUM_EVIDENCE_THRESHOLDS: dict[str, dict[str, Any]] = {
    "simple_direct": {
        "min_occurrences": 2,
        "description": "At least 2 instances of A→B",
    },
    "multi_day_sequence": {
        "min_occurrences": 2,
        "description": "At least 2 instances of the full sequence",
    },
    "cyclical": {
        "min_cycles": 2,
        "description": "Pattern appeared in at least 2 cycles",
    },
    "long_term_trend": {
        "min_weeks": 3,
        "description": "Trend visible over at least 3 weeks",
    },
}

# ---------------------------------------------------------------------------
# Collection-name mapping (actual PascalCase names from the v2 codebase)
# ---------------------------------------------------------------------------

EVENT_COLLECTIONS: list[dict[str, str]] = [
    {"module": "nutrition", "collection": "CalorieEvent"},
    {"module": "supplements", "collection": "SupplementEvent"},
    {"module": "caffeine", "collection": "CaffeineEvent"},
    {"module": "alcohol", "collection": "AlcoholEvent"},
    {"module": "training", "collection": "TrainingEvent"},
    {"module": "competition", "collection": "CompetitionEvent"},
    {"module": "sleep", "collection": "SleepEvent"},
    {"module": "recovery_checkin", "collection": "RecoveryCheckin"},
    {"module": "recovery_action", "collection": "RecoveryAction"},
    {"module": "energy", "collection": "EnergyEvent"},
    {"module": "mental_state", "collection": "MentalStateEvent"},
    {"module": "menstrual_cycle", "collection": "MenstrualCycleEvent"},
    {"module": "illness", "collection": "IllnessEvent"},
    {"module": "injury", "collection": "InjuryEvent"},
    {"module": "contextual", "collection": "ContextualEvent"},
    {"module": "hunger_satiety", "collection": "HungerSatietyEvent"},
    {"module": "body_composition", "collection": "BodyCompositionEvent"},
]


# ===================================================================
# Lambda handler
# ===================================================================


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """SQS-triggered entry point — processes one user per message.

    Gated by ``settings.PATTERNS_ENABLED``: when False (default), every
    SQS message is ack'd with a noop result so the queue drains without
    making any LLM calls.
    """
    from calorify.core.config import settings as _settings

    results: list[dict[str, Any]] = []

    if not _settings.PATTERNS_ENABLED:
        record_count = len(event.get("Records", []))
        logger.info(
            "[PATTERN-WORKER] DISABLED via PATTERNS_ENABLED — dropping %d record(s)",
            record_count,
        )
        return {
            "results": [
                {"success": True, "skipped": True, "reason": "patterns disabled"}
                for _ in range(record_count)
            ]
        }

    for record in event.get("Records", []):
        body = json.loads(record["body"])
        user_id = body["user_id"]
        job_id = body.get("job_id", f"pattern_discovery_{uuid4().hex[:12]}")

        logger.info("Starting pattern discovery for user %s (job %s)", user_id, job_id)

        try:
            result = run_pattern_discovery(user_id, job_id)
            logger.info(
                "Pattern discovery completed for user %s: %d discovered, %d inserted",
                user_id,
                result["discovery"]["patterns_discovered_by_llm"],
                result["discovery"]["patterns_inserted"],
            )
            results.append(result)
        except Exception:
            logger.exception("Pattern discovery failed for user %s", user_id)
            results.append({"success": False, "user_id": user_id, "job_id": job_id})

    return {"results": results}


# ===================================================================
# Main orchestrator
# ===================================================================


def run_pattern_discovery(user_id: str, job_id: str) -> dict[str, Any]:
    """Execute the full 5-step pattern discovery pipeline for one user."""
    start_time = utcnow()

    # Step 1: Data Gathering
    discovery_data = gather_discovery_data(user_id)

    total_events = sum(len(evts) for evts in discovery_data["events"].values())
    if total_events == 0:
        logger.info("No events found for user %s — skipping discovery", user_id)
        return _build_result(
            job_id, user_id, discovery_data, [], [], [], [], start_time
        )

    # Step 2: LLM Pattern Analysis
    discovered_patterns = analyze_patterns(discovery_data)

    # Step 3: Deduplication
    unique_patterns = deduplicate_patterns(
        discovered_patterns, discovery_data["existing_patterns"]
    )

    # Step 4: Validation
    validated_patterns = [
        p for p in unique_patterns if validate_pattern_evidence(p)
    ]

    # Step 5: Insert
    inserted_patterns = insert_discovered_patterns(validated_patterns, user_id, job_id)

    return _build_result(
        job_id,
        user_id,
        discovery_data,
        discovered_patterns,
        unique_patterns,
        validated_patterns,
        inserted_patterns,
        start_time,
    )


# ===================================================================
# Step 1: Data Gathering (11_FLOW_PATTERN_DISCOVERY.md)
# ===================================================================


def gather_discovery_data(user_id: str) -> dict[str, Any]:
    """Fetch last 8 days of events, module memories, and existing patterns."""
    db = get_db()
    eight_days_ago = utcnow() - timedelta(days=8)

    # Fetch events from all 17 event collections
    all_events: dict[str, list[dict[str, Any]]] = {}
    for ec in EVENT_COLLECTIONS:
        try:
            cursor = db[ec["collection"]].find({
                "user_id": user_id,
                "event_date": {"$gte": eight_days_ago},
                "deleted": False,
            }).sort("event_date", 1)
            all_events[ec["module"]] = [_serialise_doc(doc) for doc in cursor]
        except Exception:
            logger.exception(
                "Failed to gather events from %s for user %s",
                ec["collection"],
                user_id,
            )
            all_events[ec["module"]] = []

    # Fetch VoiceAIMemory for user profile and goals
    voice_ai_memory = db["VoiceAIMemory"].find_one({"user_id": user_id})
    user_profile = None
    user_goals = None
    module_memories: dict[str, Any] = {}

    if voice_ai_memory:
        user_profile = voice_ai_memory.get("user_profile")
        user_goals = voice_ai_memory.get("goals")

        # Fetch module memories referenced from VoiceAIMemory
        module_memory_refs = voice_ai_memory.get("module_memory", {})
        for module_name, memory_id in module_memory_refs.items():
            if memory_id:
                try:
                    memory_collection = _get_memory_collection_name(module_name)
                    mem_doc = db[memory_collection].find_one({"_id": memory_id})
                    if mem_doc:
                        module_memories[module_name] = _serialise_doc(mem_doc)
                except Exception:
                    logger.debug(
                        "Could not fetch memory for module %s", module_name
                    )

    # Fetch existing patterns (to avoid duplicates in Step 3)
    pattern_repo = PatternRepository(db)
    existing_patterns = pattern_repo.get_by_user(user_id)

    return {
        "events": all_events,
        "module_memories": module_memories,
        "existing_patterns": existing_patterns,
        "user_profile": user_profile,
        "user_goals": user_goals,
    }


# ===================================================================
# Step 2: LLM Pattern Analysis (11_FLOW_PATTERN_DISCOVERY.md)
# ===================================================================


def analyze_patterns(discovery_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Send data to LLM and get back discovered patterns."""
    llm = get_llm_provider("openai")

    # Format events by module (only modules with data)
    formatted_events = ""
    for module, events in discovery_data["events"].items():
        if events:
            formatted_events += f"\n## {module.upper()} ({len(events)} events)\n"
            for evt in events:
                formatted_events += f"- {json.dumps(evt, default=str)}\n"

    # Format module memories
    formatted_memories = ""
    for module, memory in discovery_data["module_memories"].items():
        formatted_memories += f"\n## {module}\n{json.dumps(memory, default=str)}\n"

    # Format existing patterns for dedup awareness
    formatted_existing = ""
    for pattern in discovery_data["existing_patterns"]:
        formatted_existing += (
            f"- [{pattern.pattern_type.value}] {pattern.pattern_name}: "
            f"{pattern.pattern_description}\n"
        )

    user_profile = json.dumps(discovery_data["user_profile"], default=str) if discovery_data["user_profile"] else "Not available"
    user_goals = json.dumps(discovery_data["user_goals"], default=str) if discovery_data["user_goals"] else "Not available"

    messages = build_pattern_analysis_messages(
        user_profile=user_profile,
        user_goals=user_goals,
        formatted_events=formatted_events,
        formatted_memories=formatted_memories,
        formatted_existing=formatted_existing,
    )

    try:
        result = llm.complete_structured(
            messages=messages,
            response_model=PatternDiscoveryResponse,
        )
        if isinstance(result, dict):
            discovered = result.get("discovered_patterns", [])
        else:
            discovered = result.discovered_patterns if hasattr(result, "discovered_patterns") else []
        # Convert Pydantic models to dicts for downstream .get() access
        discovered = [
            p.model_dump() if hasattr(p, "model_dump") else (p if isinstance(p, dict) else {})
            for p in discovered
        ]
        logger.info("LLM discovered %d patterns", len(discovered))
        return discovered
    except Exception:
        logger.exception("LLM pattern analysis failed")
        return []


# ===================================================================
# Step 3: Deduplication (11_FLOW_PATTERN_DISCOVERY.md)
# ===================================================================


def deduplicate_patterns(
    discovered_patterns: list[dict[str, Any]],
    existing_patterns: list[Pattern],
) -> list[dict[str, Any]]:
    """Remove duplicates by checking type + module overlap, then LLM similarity."""
    if not existing_patterns or not discovered_patterns:
        return discovered_patterns

    unique_patterns: list[dict[str, Any]] = []

    for discovered in discovered_patterns:
        # Check for same type + overlapping modules
        potential_duplicates = [
            existing
            for existing in existing_patterns
            if existing.pattern_type.value == discovered.get("pattern_type")
            and _arrays_overlap(
                existing.modules_involved,
                discovered.get("modules_involved", []),
            )
        ]

        if not potential_duplicates:
            unique_patterns.append(discovered)
            continue

        # LLM-assisted similarity check
        is_duplicate = _llm_similarity_check(discovered, potential_duplicates)

        if not is_duplicate:
            unique_patterns.append(discovered)
        else:
            logger.info(
                "Skipping duplicate pattern: '%s' — similar to existing pattern",
                discovered.get("pattern_name", "unknown"),
            )

    logger.info(
        "Deduplication: %d discovered → %d unique",
        len(discovered_patterns),
        len(unique_patterns),
    )
    return unique_patterns


def _llm_similarity_check(
    discovered: dict[str, Any],
    potential_duplicates: list[Pattern],
) -> bool:
    """Use LLM to check if a discovered pattern is a duplicate.

    Per error handling table in 11_FLOW_PATTERN_DISCOVERY.md:
    'Deduplication LLM call fails → Assume NOT a duplicate (conservative)'
    """
    try:
        llm = get_llm_provider("openai")

        formatted_duplicates = ""
        for p in potential_duplicates:
            formatted_duplicates += (
                f"- pattern_id: {p.pattern_id}\n"
                f"  type: {p.pattern_type.value}\n"
                f"  name: {p.pattern_name}\n"
                f"  description: {p.pattern_description}\n"
                f"  modules: {p.modules_involved}\n\n"
            )

        messages = build_dedup_similarity_messages(
            discovered_pattern_json=json.dumps(discovered, default=str),
            formatted_existing_patterns=formatted_duplicates,
        )

        result = llm.complete_structured(
            messages=messages,
            response_model=DedupResponse,
        )
        if isinstance(result, dict):
            return result.get("is_duplicate", False)
        return result.is_duplicate if hasattr(result, "is_duplicate") else False
    except Exception:
        logger.exception("LLM similarity check failed — assuming NOT duplicate")
        return False


# ===================================================================
# Step 4: Validation (11_FLOW_PATTERN_DISCOVERY.md)
# ===================================================================


def validate_pattern_evidence(pattern: dict[str, Any]) -> bool:
    """Check that a pattern meets minimum evidence thresholds."""
    pattern_type = pattern.get("pattern_type", "")
    threshold = MINIMUM_EVIDENCE_THRESHOLDS.get(pattern_type)

    if not threshold:
        logger.warning("Unknown pattern_type '%s' — failing validation", pattern_type)
        return False

    occurrences = pattern.get("occurrences_found", 0)

    if pattern_type in ("simple_direct", "multi_day_sequence"):
        if occurrences < threshold["min_occurrences"]:
            logger.info(
                "Pattern '%s' below threshold: %d < %d occurrences",
                pattern.get("pattern_name", "unknown"),
                occurrences,
                threshold["min_occurrences"],
            )
            return False
        return True

    if pattern_type == "cyclical":
        if occurrences < threshold["min_cycles"]:
            logger.info(
                "Cyclical pattern '%s' below threshold: %d < %d cycles",
                pattern.get("pattern_name", "unknown"),
                occurrences,
                threshold["min_cycles"],
            )
            return False
        return True

    if pattern_type == "long_term_trend":
        trend_data = pattern.get("long_term_trend_data") or {}
        time_window = trend_data.get("time_window_days", 0)
        if time_window < threshold["min_weeks"] * 7:
            logger.info(
                "Trend '%s' below threshold: %d days < %d days required",
                pattern.get("pattern_name", "unknown"),
                time_window,
                threshold["min_weeks"] * 7,
            )
            return False
        return True

    return False


# ===================================================================
# Step 5: Insert (11_FLOW_PATTERN_DISCOVERY.md)
# ===================================================================


def insert_discovered_patterns(
    validated_patterns: list[dict[str, Any]],
    user_id: str,
    job_id: str,
) -> list[dict[str, Any]]:
    """Create Pattern documents in the collection for each validated pattern."""
    db = get_db()
    repo = PatternRepository(db)
    now = utcnow()
    inserted: list[dict[str, Any]] = []

    for raw in validated_patterns:
        try:
            pattern_id = generate_pattern_id(raw)

            pattern = Pattern(
                user_id=user_id,
                pattern_id=pattern_id,
                pattern_type=PatternType(raw["pattern_type"]),
                pattern_name=raw["pattern_name"],
                pattern_description=raw["pattern_description"],
                modules_involved=raw.get("modules_involved", []),
                confidence=PatternConfidence.OBSERVING,
                state=PatternState.ACTIVE,
                simple_direct_data=raw.get("simple_direct_data"),
                multi_day_sequence_data=raw.get("multi_day_sequence_data"),
                cyclical_data=raw.get("cyclical_data"),
                long_term_trend_data=raw.get("long_term_trend_data"),
                warning_text=raw.get("warning_text"),
                suggestion_text=raw.get("suggestion_text"),
                encouragement_text=raw.get("encouragement_text"),
                insight_text=raw.get("insight_text"),
                intervention_type=raw.get("intervention_type", "insight"),
                impact_level=raw.get("impact_level", "medium"),
                actionability=raw.get("actionability", "awareness_only"),
                when_to_surface=raw.get("when_to_surface", {}),
                supporting_evidence=raw.get("supporting_evidence", []),
                relevance_score=calculate_initial_relevance_score(raw),
                discovered_at=now,
                last_validated=now,
                discovery_job_id=job_id,
                created_at=now,
                updated_at=now,
            )

            doc_id = repo.create(pattern)
            inserted.append({
                "pattern_id": pattern_id,
                "_id": doc_id,
                "pattern_type": raw["pattern_type"],
                "pattern_name": raw["pattern_name"],
            })
            logger.info("Discovered new pattern: '%s' (%s)", raw["pattern_name"], pattern_id)
        except Exception:
            logger.exception(
                "Failed to insert pattern '%s'", raw.get("pattern_name", "unknown")
            )

    return inserted


# ===================================================================
# Helper functions (11_FLOW_PATTERN_DISCOVERY.md)
# ===================================================================


def generate_pattern_id(pattern: dict[str, Any]) -> str:
    """Generate a human-readable pattern ID from the pattern name."""
    name = pattern.get("pattern_name", "unknown")
    base = re.sub(r"[^a-z0-9\s]", "", name.lower())
    base = re.sub(r"\s+", "_", base).strip("_")[:40]

    sequence = str(uuid4().hex[:6])
    return f"{base}_{sequence}"


def calculate_initial_relevance_score(pattern: dict[str, Any]) -> float:
    """Calculate initial relevance score (0–100) based on impact and actionability."""
    score = 50.0

    # Boost for high impact
    impact = pattern.get("impact_level", "medium")
    if impact == "high":
        score += 20
    elif impact == "medium":
        score += 10

    # Boost for actionability
    actionability = pattern.get("actionability", "awareness_only")
    if actionability == "highly_actionable":
        score += 15
    elif actionability == "moderately_actionable":
        score += 5

    # Boost for multiple occurrences
    occurrences = pattern.get("occurrences_found", 0)
    if occurrences >= 5:
        score += 10
    elif occurrences >= 3:
        score += 5

    return min(score, 100.0)


def _arrays_overlap(arr1: list[str], arr2: list[str]) -> bool:
    """Check if two string lists share at least one element."""
    return bool(set(arr1) & set(arr2))


def _serialise_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Make a MongoDB document JSON-serialisable (ObjectId → str)."""
    result = {}
    for key, value in doc.items():
        if isinstance(value, ObjectId):
            result[key] = str(value)
        elif isinstance(value, datetime):
            result[key] = value.isoformat()
        elif isinstance(value, dict):
            result[key] = _serialise_doc(value)
        elif isinstance(value, list):
            result[key] = [
                _serialise_doc(item) if isinstance(item, dict) else
                str(item) if isinstance(item, ObjectId) else
                item.isoformat() if isinstance(item, datetime) else
                item
                for item in value
            ]
        else:
            result[key] = value
    return result


def _get_memory_collection_name(module_name: str) -> str:
    """Derive the memory collection name from a module name.

    Convention: PascalCase + 'Memory', e.g. 'nutrition' → 'NutritionMemory'.
    """
    parts = module_name.split("_")
    pascal = "".join(part.capitalize() for part in parts)
    return f"{pascal}Memory"


def _build_result(
    job_id: str,
    user_id: str,
    discovery_data: dict[str, Any],
    discovered: list[dict[str, Any]],
    unique: list[dict[str, Any]],
    validated: list[dict[str, Any]],
    inserted: list[dict[str, Any]],
    start_time: datetime,
) -> dict[str, Any]:
    """Build the standard job result dict (11_FLOW_PATTERN_DISCOVERY.md — Job Return)."""
    total_events = sum(len(evts) for evts in discovery_data["events"].values())
    modules_with_data = [
        m for m, evts in discovery_data["events"].items() if evts
    ]

    return {
        "success": True,
        "job_id": job_id,
        "user_id": user_id,
        "data_gathered": {
            "total_events_analyzed": total_events,
            "modules_with_data": modules_with_data,
            "existing_patterns_count": len(discovery_data["existing_patterns"]),
        },
        "discovery": {
            "patterns_discovered_by_llm": len(discovered),
            "after_deduplication": len(unique),
            "after_validation": len(validated),
            "patterns_inserted": len(inserted),
        },
        "inserted_patterns": inserted,
        "execution_metadata": {
            "started_at": start_time.isoformat(),
            "completed_at": utcnow().isoformat(),
            "duration_ms": int((utcnow() - start_time).total_seconds() * 1000),
        },
    }


