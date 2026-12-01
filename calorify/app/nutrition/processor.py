"""
Async nutrition event processor — processes food analysis in background.

Called by SQS consumer or inline fallback. Runs the food analysis pipeline,
updates the CalorieEvent, updates daily protein tracking, AND fans out
derived events to caffeine/alcohol/supplements modules based on
effect_tags returned by the LLM (see _emit_derived_events).
"""

from __future__ import annotations

import base64
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId

logger = logging.getLogger(__name__)


def process_nutrition_event(event_id: str, user_id: str, db: Any) -> None:
    """Process a single nutrition event through the food analysis pipeline.

    Fetches the event from MongoDB, runs the appropriate analysis path
    (image or text), writes results back to the document, and updates
    daily protein tracking.
    """
    from calorify.app.nutrition.food_analysis.helpers import convert_llm_meal_to_event_data
    from calorify.app.nutrition.food_analysis.service import FoodAnalysisService
    from calorify.app.protein.service import update_daily_protein

    logger.info(
        "[NUTRITION-PROCESS] START event_id=%s user=%s",
        event_id,
        user_id,
    )

    oid = ObjectId(event_id) if ObjectId.is_valid(event_id) else event_id
    doc = db["CalorieEvent"].find_one({"_id": oid})
    if not doc:
        logger.error(
            "[NUTRITION-PROCESS] ✗ event_id=%s NOT FOUND in CalorieEvent collection",
            event_id,
        )
        return

    service = FoodAnalysisService()
    description = doc.get("user_instructions", "")
    image_urls = doc.get("images", [])

    logger.info(
        "[NUTRITION-PROCESS] event_id=%s images=%d description=%r",
        event_id,
        len(image_urls),
        (description[:60] + "...") if description and len(description) > 60 else description,
    )

    try:
        if image_urls:
            # Download images from S3 and encode as base64 for the vision pipeline
            from calorify.core.s3 import S3Service

            bucket = os.environ.get("S3_BUCKET", "calorify-images")
            s3 = S3Service(bucket_name=bucket)
            images_base64: list[str] = []
            logger.info(
                "[NUTRITION-PROCESS] downloading %d image(s) from S3 bucket=%s",
                len(image_urls),
                bucket,
            )
            for i, url in enumerate(image_urls):
                try:
                    img_bytes = s3.download_image(url)
                    images_base64.append(base64.b64encode(img_bytes).decode())
                    logger.info(
                        "[NUTRITION-PROCESS]   image[%d] downloaded: %d bytes",
                        i,
                        len(img_bytes),
                    )
                except Exception as dl_exc:
                    logger.exception(
                        "[NUTRITION-PROCESS] ✗ S3 download FAILED for image[%d] url=%s: %s",
                        i,
                        url,
                        dl_exc,
                    )
                    raise
            logger.info(
                "[NUTRITION-PROCESS] → calling service.analyze_image with %d image(s) (OpenAI vision)",
                len(images_base64),
            )
            result = service.analyze_image(images_base64, description)
            logger.info("[NUTRITION-PROCESS] ← analyze_image returned")
        else:
            # Text path — build description from stored food names if empty
            if not description:
                foods = doc.get("foods", [])
                description = ", ".join(
                    f.get("food_name", "") for f in foods if f.get("food_name")
                )
            if not description:
                logger.warning(
                    "[NUTRITION-PROCESS] ✗ No description or images for event_id=%s — marking FAILED",
                    event_id,
                )
                db["CalorieEvent"].update_one(
                    {"_id": oid},
                    {"$set": {
                        "processing_status": "failed",
                        "error_message": "No description or images available for analysis",
                    }},
                )
                return

            logger.info(
                "[NUTRITION-PROCESS] → calling service.analyze_text (LLM text path)",
            )
            result = service.analyze_text(description)
            logger.info("[NUTRITION-PROCESS] ← analyze_text returned")

        foods, totals = convert_llm_meal_to_event_data(result)

        # The LLM picks meal_type from the dish list (Step 3 prompt
        # section #8). If it returned a non-null value, override the
        # client-supplied default — the LLM has more context (it's
        # looking at the actual food). If null, leave the existing
        # meal_type alone so the client's pick stands.
        update_set = {
            "foods": [f.model_dump() for f in foods],
            "total_calories": totals["total_calories"],
            "total_protein_g": totals["total_protein"],
            "total_carbs_g": totals["total_carbohydrates"],
            "total_fat_g": totals["total_fats"],
            "is_food": result.is_food,
            "meal_name": result.meal_name,
            "processing_status": "completed",
            "processing_completed_at": datetime.now(timezone.utc),
            "raw_analysis": result.model_dump(),
        }

        llm_meal_type = getattr(result, "meal_type", None)
        if llm_meal_type:
            update_set["meal_type"] = llm_meal_type
            logger.info(
                "[NUTRITION-PROCESS] LLM set meal_type=%r (overriding client value)",
                llm_meal_type,
            )

        db["CalorieEvent"].update_one(
            {"_id": oid},
            {"$set": update_set},
        )

        logger.info(
            "[NUTRITION-PROCESS] ✓ DONE event_id=%s: %.0f cal, %.1fg protein, meal=%r, type=%s",
            event_id,
            totals["total_calories"],
            totals["total_protein"],
            result.meal_name,
            llm_meal_type or "<unchanged>",
        )

        # Update daily protein tracking. Pass the meal's event_date so the
        # bucket lands on the correct user-local day (not UTC).
        if totals["total_protein"] > 0:
            update_daily_protein(
                user_id,
                event_id,
                totals["total_protein"],
                db,
                event_date=doc.get("event_date"),
            )
            logger.info(
                "[NUTRITION-PROCESS] ✓ daily protein updated (+%.1fg) for user=%s",
                totals["total_protein"],
                user_id,
            )

        # Fan out derived events (caffeine/alcohol/supplements) based
        # on effect_tags + per-tag detail fields the LLM filled per dish.
        try:
            user_tz = _get_user_timezone(user_id, db)
            _emit_derived_events(
                foods=foods,
                user_id=user_id,
                parent_event_id=event_id,
                event_date=doc.get("event_date") or datetime.now(timezone.utc),
                user_tz=user_tz,
                db=db,
            )
        except Exception as derive_exc:
            # Don't fail the meal processing if derivation breaks —
            # the meal itself is fine, the user just won't see the
            # auto-tagged caffeine/alcohol/supplement events.
            logger.exception(
                "[NUTRITION-PROCESS] ✗ derived event fan-out FAILED for event_id=%s: %s",
                event_id,
                derive_exc,
            )

    except Exception as exc:
        logger.exception(
            "[NUTRITION-PROCESS] ✗ FAILED event_id=%s user=%s: %s",
            event_id,
            user_id,
            exc,
        )
        db["CalorieEvent"].update_one(
            {"_id": oid},
            {"$set": {
                "processing_status": "failed",
                "error_message": str(exc),
            }},
        )


# ---------------------------------------------------------------------------
# Derived events fan-out
# ---------------------------------------------------------------------------
#
# DESIGN INVARIANTS — read these before changing anything below.
#
# 1. **Single source of truth = LLM dish name.** We do NOT pattern-match,
#    infer enums, or maintain keyword lists. Whatever the food-analysis LLM
#    put in `dish.food_name` becomes `drink_name` / `supplement_name`
#    verbatim. This mirrors v1's mechanism (which never categorised either)
#    and means we never have to maintain inference helpers as new drinks /
#    supplements come on the market.
#
# 2. **Idempotent re-emit.** Before creating any derived events for a parent
#    meal, we DELETE every existing derived event with
#    `derived_from_event_id == parent_event_id`. This makes:
#      - SQS retries safe (re-processing the same meal doesn't duplicate)
#      - Edits safe (re-running after the user changes the meal description
#        cleanly resets the derived events)
#      - Manual reprocessing safe
#    Same code path handles all three cases.
#
# 3. **No double-counted protein.** The nutrition processor calls
#    `update_daily_protein()` for the meal's `total_protein_g`. The derived
#    SupplementEvent we create here MUST NOT trigger another call. The
#    `_track_supplement_protein` worker (in postConversationWorker) only
#    runs for voice-conversation events, not for derived events created
#    inline here, so the invariant holds naturally — but if you ever wire
#    that worker to also run for `EventSource.DERIVED_FROM_MEAL` events,
#    you'll re-introduce the double-count. Don't.
#
# 4. **Failures are non-fatal.** Each module fan-out is wrapped in its own
#    try/except. A broken alcohol fan-out must never block a successful
#    meal log. The parent NutritionEvent is the source of truth; derived
#    events are a convenience layer.
#
# 5. **To add a new derived module** (e.g. hydration, sodium tracking):
#    a. Add the tag value to LLMDish.effect_tags Literal in response_models.py
#    b. Add a section to the prompt in prompts.py STEP_3_V3
#    c. Add a new branch in this file's `_emit_derived_events` dispatch
#    d. Add `derived_from_event_id` to that module's schema
#    e. Add the collection name to the cascade-delete list in
#       NutritionService._cascade_delete_derived_events
#    Five steps, no schema migration needed.
# ---------------------------------------------------------------------------


def _emit_derived_events(
    foods: list,
    user_id: str,
    parent_event_id: str,
    event_date: Any,
    user_tz: str,
    db: Any,
) -> None:
    """Create CaffeineEvent / AlcoholEvent / SupplementEvent rows for any
    food items the LLM tagged via ``effect_tags``. Idempotent — safe to
    re-run for retries and edits.

    The detail fields on each derived row (caffeine_mg, source, size,
    drink_type, abv_percent, dosage, etc.) are filled from the matching
    LLM-populated fields on each FoodItem (see FoodItem in nutrition/schema.py
    and LLMDish in food_analysis/response_models.py). This file does NOT
    pattern-match drink names — the LLM is the source of truth.

    ``user_tz`` is the user's IANA timezone (e.g. "Asia/Kolkata"). Used to
    format ``time_consumed`` strings ("1:30 PM") so the caffeine detail
    screen can render local times instead of UTC.
    """
    if not foods:
        return

    # ----- Step 1: idempotency — clear any existing derived events -----
    # This makes the function a complete reset rather than additive,
    # which means: SQS retries don't duplicate, edits don't accumulate,
    # and manual reprocessing always produces the same final state.
    _clear_existing_derived_events(parent_event_id, db)

    # ----- Step 2: bucket dishes by tag -----
    caffeine_dishes = []
    alcohol_dishes = []
    supplement_dishes = []
    for food in foods:
        tags = getattr(food, "effect_tags", None) or []
        if "caffeine" in tags:
            caffeine_dishes.append(food)
        if "alcohol" in tags:
            alcohol_dishes.append(food)
        if "supplement" in tags:
            supplement_dishes.append(food)

    if not (caffeine_dishes or alcohol_dishes or supplement_dishes):
        return

    # Pre-compute the user-local time string once — every derived event
    # for a meal shares the same local time of day.
    time_consumed = _format_time_in_user_tz(event_date, user_tz)

    logger.info(
        "[NUTRITION-PROCESS] derived fan-out: parent=%s caffeine=%d alcohol=%d supplements=%d local_time=%s",
        parent_event_id,
        len(caffeine_dishes),
        len(alcohol_dishes),
        len(supplement_dishes),
        time_consumed,
    )

    # ----- Step 3: per-module emit (each wrapped to be non-fatal) -----
    if caffeine_dishes:
        _emit_caffeine_events(
            caffeine_dishes, user_id, parent_event_id, event_date, time_consumed, db,
        )
    if alcohol_dishes:
        _emit_alcohol_event(
            alcohol_dishes, user_id, parent_event_id, event_date, db,
        )
    if supplement_dishes:
        _emit_supplement_event(
            supplement_dishes, user_id, parent_event_id, event_date, db,
        )


def _get_user_timezone(user_id: str, db: Any) -> str:
    """Look up the user's IANA timezone string. Falls back to UTC if
    the User doc is missing or has no timezone set."""
    try:
        doc = db["User"].find_one({"user_id": user_id}, {"timezone": 1})
        tz = (doc or {}).get("timezone")
        if tz:
            return tz
    except Exception as exc:
        logger.warning("[NUTRITION-PROCESS] failed to fetch User.timezone for %s: %s", user_id, exc)
    return "UTC"


def _format_time_in_user_tz(event_date: Any, user_tz: str) -> Optional[str]:
    """Format ``event_date`` as a 12-hour time string ("1:30 PM") in the
    user's timezone. Returns None if event_date is missing or unparseable.
    """
    try:
        from zoneinfo import ZoneInfo
        if isinstance(event_date, str):
            event_date = datetime.fromisoformat(event_date.replace("Z", "+00:00"))
        if not isinstance(event_date, datetime):
            return None
        if event_date.tzinfo is None:
            event_date = event_date.replace(tzinfo=timezone.utc)
        try:
            local = event_date.astimezone(ZoneInfo(user_tz))
        except Exception:
            local = event_date.astimezone(ZoneInfo("UTC"))
        # %-I is non-portable (GNU libc only). Strip leading zero manually.
        return local.strftime("%I:%M %p").lstrip("0")
    except Exception as exc:
        logger.warning("[NUTRITION-PROCESS] _format_time_in_user_tz failed: %s", exc)
        return None


def _clear_existing_derived_events(parent_event_id: str, db: Any) -> None:
    """Hard-delete any derived events from a previous run of this meal.

    Uses ``delete_many`` rather than soft-delete because these rows are
    completely owned by the parent meal — they have no independent
    history worth preserving. If the parent is being re-emitted, the
    old derived events are stale by definition.
    """
    for collection_name in ("CaffeineEvent", "AlcoholEvent", "SupplementEvent"):
        try:
            result = db[collection_name].delete_many(
                {"derived_from_event_id": parent_event_id},
            )
            if result.deleted_count > 0:
                logger.info(
                    "[NUTRITION-PROCESS] cleared %d stale derived row(s) from %s for parent %s",
                    result.deleted_count,
                    collection_name,
                    parent_event_id,
                )
        except Exception as exc:
            logger.warning(
                "[NUTRITION-PROCESS] failed to clear stale derived %s for parent %s: %s",
                collection_name, parent_event_id, exc,
            )


def _emit_caffeine_events(
    dishes: list,
    user_id: str,
    parent_event_id: str,
    event_date: Any,
    time_consumed: Optional[str],
    db: Any,
) -> None:
    """Create one CaffeineEvent per caffeinated dish.

    Reads LLM-filled detail fields off each FoodItem:
      drink_name      <- food.food_name (LLM free text)
      caffeine_mg     <- food.caffeine_mg
      source          <- food.caffeine_source
      size            <- food.caffeine_size
      time_consumed   <- caller-supplied (formatted in user's timezone)

    No inference, no pattern matching — the LLM is told to fill these
    fields whenever it tags a dish with "caffeine" (see prompts.py
    section #6). Anything still null after this means the LLM either
    declined to fill it or the dish wasn't actually caffeinated.
    """
    from calorify.core.enums import EventSource
    from calorify.app.caffeine.repository import CaffeineRepository
    from calorify.app.caffeine.service import CaffeineService

    repo = CaffeineRepository(db)
    service = CaffeineService(repo)

    for dish in dishes:
        drink_name = getattr(dish, "food_name", None) or "Caffeinated drink"
        try:
            event_id = service.create(
                event_data={
                    "module": "caffeine",
                    "event_date": event_date,
                    "drink_name": drink_name,
                    "caffeine_mg": getattr(dish, "caffeine_mg", None),
                    "source": getattr(dish, "caffeine_source", None),
                    "size": getattr(dish, "caffeine_size", None),
                    "time_consumed": time_consumed,
                    "notes": f"Auto-derived from meal {parent_event_id}",
                    "derived_from_event_id": parent_event_id,
                },
                user_id=user_id,
                source=EventSource.DERIVED_FROM_MEAL,
            )
            logger.info(
                "[NUTRITION-PROCESS]   ✓ derived CaffeineEvent %s for '%s' (mg=%s, source=%s, size=%s, time=%s)",
                event_id,
                drink_name,
                getattr(dish, "caffeine_mg", None),
                getattr(dish, "caffeine_source", None),
                getattr(dish, "caffeine_size", None),
                time_consumed,
            )
        except Exception as exc:
            logger.exception(
                "[NUTRITION-PROCESS]   ✗ failed to derive CaffeineEvent for '%s': %s",
                drink_name, exc,
            )


def _emit_alcohol_event(
    dishes: list, user_id: str, parent_event_id: str, event_date: Any, db: Any,
) -> None:
    """Create a single AlcoholEvent containing all alcoholic dishes from
    the meal as drinks[]. One event per meal is the natural granularity.

    Reads LLM-filled detail fields off each FoodItem:
      drink_name   <- food.food_name
      drink_type   <- food.alcohol_drink_type
      size         <- food.alcohol_size
      abv_percent  <- food.alcohol_abv_percent
      quantity     <- food.alcohol_quantity (default 1 if null)
    """
    from calorify.core.enums import EventSource
    from calorify.app.alcohol.repository import AlcoholRepository
    from calorify.app.alcohol.service import AlcoholService

    repo = AlcoholRepository(db)
    service = AlcoholService(repo)

    drinks = []
    for d in dishes:
        drinks.append({
            "drink_name": getattr(d, "food_name", None) or "Alcoholic drink",
            "drink_type": getattr(d, "alcohol_drink_type", None),
            "size": getattr(d, "alcohol_size", None),
            "abv_percent": getattr(d, "alcohol_abv_percent", None),
            "quantity": getattr(d, "alcohol_quantity", None) or 1,
        })

    try:
        event_id = service.create(
            event_data={
                "module": "alcohol",
                "event_date": event_date,
                "drinks": drinks,
                "notes": f"Auto-derived from meal {parent_event_id}",
                "derived_from_event_id": parent_event_id,
            },
            user_id=user_id,
            source=EventSource.DERIVED_FROM_MEAL,
        )
        logger.info(
            "[NUTRITION-PROCESS]   ✓ derived AlcoholEvent %s with %d drink(s): %s",
            event_id, len(drinks),
            [d["drink_name"] for d in drinks],
        )
    except Exception as exc:
        logger.exception(
            "[NUTRITION-PROCESS]   ✗ failed to derive AlcoholEvent: %s", exc,
        )


def _emit_supplement_event(
    dishes: list, user_id: str, parent_event_id: str, event_date: Any, db: Any,
) -> None:
    """Create a single SupplementEvent containing each tagged dish as a
    SupplementItem. Covers protein shakes AND non-protein supplements
    (creatine, fish oil, vitamins, etc.) — see prompts.py section #6
    for the LLM's tag rules.

    NOTE on protein double-counting: the meal's `total_protein_g` is
    already added to DailyProteinTracking by the surrounding processor
    via `update_daily_protein`. The `_track_supplement_protein` worker
    is voice-only and never sees these derived events, so there is no
    double counting today. Do not change that without auditing.
    """
    from calorify.core.enums import EventSource
    from calorify.app.supplements.repository import SupplementsRepository
    from calorify.app.supplements.service import SupplementsService

    repo = SupplementsRepository(db)
    service = SupplementsService(repo)

    supplements_taken = [
        {
            "supplement_name": getattr(d, "food_name", None) or "Supplement",
            # Prefer the LLM-filled supplement_dosage (free text from label /
            # user, e.g. "1 scoop", "5g", "1000mg"). Fall back to the dish's
            # discrete `quantity` field ("nos") if dosage wasn't filled.
            "dosage": getattr(d, "supplement_dosage", None)
                      or getattr(d, "quantity", None),
            "brand": getattr(d, "supplement_brand", None),
            "taken": True,
            "protein_g": getattr(d, "protein_g", None),
        }
        for d in dishes
    ]

    try:
        event_id = service.create(
            event_data={
                "module": "supplements",
                "event_date": event_date,
                "supplements_taken": supplements_taken,
                "notes": f"Auto-derived from meal {parent_event_id}",
                "derived_from_event_id": parent_event_id,
            },
            user_id=user_id,
            source=EventSource.DERIVED_FROM_MEAL,
        )
        logger.info(
            "[NUTRITION-PROCESS]   ✓ derived SupplementEvent %s with %d item(s)",
            event_id, len(supplements_taken),
        )
    except Exception as exc:
        logger.exception(
            "[NUTRITION-PROCESS]   ✗ failed to derive SupplementEvent: %s", exc,
        )
