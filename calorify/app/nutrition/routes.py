"""
Nutrition-specific API routes for food analysis.

Async flow:
1. POST /v2/nutrition/analyze → validate, upload S3, create event, enqueue SQS → return event_id
2. GET /v2/nutrition/events/{event_id}/status → poll for result
"""

from __future__ import annotations

import base64
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import NutritionAnalyzeResponse, NutritionEventStatusResponse
from calorify.app.nutrition.repository import NutritionRepository
from calorify.app.nutrition.schema import MealType, NutritionEvent, ProcessingStatus
from calorify.core.enums import EventSource

logger = logging.getLogger(__name__)

MAX_IMAGES = 4
# No pre-check on raw upload size — V1 never had one. The PIL normalize
# step below handles compression (down to ~300–800 KB JPEG), so a large
# raw upload is fine as long as Pillow can decode it.

router = APIRouter(prefix="/v2/nutrition", tags=["nutrition"])


@router.post("/analyze", status_code=202, response_model=NutritionAnalyzeResponse)
async def analyze_food(
    images: list[UploadFile] = File(default=[]),
    description: Optional[str] = Form(default=None),
    meal_type: Optional[str] = Form(default=None),
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Submit food for analysis. Returns immediately with event_id.

    Accepts up to 4 images (any reasonable size — normalized server-side
    to JPEG matching V1's pipeline) and/or a text description. Processing
    happens asynchronously via SQS.
    """
    user_id: str = user["uid"]

    # Diagnostic entry log — shows exactly what arrived at the handler.
    desc_preview = (description[:60] + "...") if description and len(description) > 60 else description
    logger.info(
        "[NUTRITION-ANALYZE] ENTRY user=%s images=%d description=%r meal_type=%s",
        user_id,
        len(images) if images else 0,
        desc_preview,
        meal_type,
    )

    # Validate: at least one input
    if not images and not description:
        logger.warning(
            "[NUTRITION-ANALYZE] REJECTED user=%s: no images and no description",
            user_id,
        )
        raise HTTPException(400, "Provide at least one image or a meal description")

    # Image validation
    if len(images) > MAX_IMAGES:
        logger.warning(
            "[NUTRITION-ANALYZE] REJECTED user=%s: too many images (%d > %d)",
            user_id,
            len(images),
            MAX_IMAGES,
        )
        raise HTTPException(400, f"Maximum {MAX_IMAGES} images allowed")

    # Read bytes + normalize every upload to a valid JPEG, matching the V1
    # pipeline. V1 did this (via src/utils/image_utils.process_images_from_request)
    # so that HEIC / Live Photo / mislabeled-extension uploads would be safely
    # re-encoded before they ever reached S3 or the OpenAI vision API. Without
    # this step, iPhones occasionally send HEIC bytes through image_picker
    # which OpenAI rejects with "not a valid image".
    from calorify.core.image_utils import normalize_image_to_jpeg

    validated_images: list[bytes] = []
    for img in images:
        content = await img.read()
        size = len(content)
        logger.info(
            "[NUTRITION-ANALYZE] image %r: %d bytes (%.1f KB) raw",
            img.filename,
            size,
            size / 1024,
        )

        try:
            jpeg_bytes, stats = normalize_image_to_jpeg(content)
        except Exception as exc:
            logger.exception(
                "[NUTRITION-ANALYZE] REJECTED user=%s: could not decode image %r: %s",
                user_id,
                img.filename,
                exc,
            )
            raise HTTPException(
                400,
                f"Could not decode image {img.filename}: unsupported or corrupt file",
            ) from exc

        logger.info(
            "[NUTRITION-ANALYZE] image %r normalized: %s %s → JPEG %s q=%d (%.1fKB → %.1fKB)",
            img.filename,
            stats["mode_before"],
            stats["original_dimensions"],
            stats["final_dimensions"],
            stats["quality"],
            stats["original_size"] / 1024,
            stats["final_size"] / 1024,
        )
        validated_images.append(jpeg_bytes)

    # Upload to S3
    image_urls: list[str] = []
    if validated_images:
        from calorify.core.s3 import S3Service

        bucket = os.environ.get("S3_BUCKET", "calorify-images")
        s3 = S3Service(bucket_name=bucket)
        logger.info(
            "[NUTRITION-ANALYZE] uploading %d image(s) to S3 bucket=%s",
            len(validated_images),
            bucket,
        )
        for i, img_data in enumerate(validated_images):
            try:
                url = s3.upload_image(img_data)
                image_urls.append(url)
                logger.info("[NUTRITION-ANALYZE]   image[%d] → %s", i, url)
            except Exception as exc:
                logger.exception(
                    "[NUTRITION-ANALYZE] S3 upload FAILED for image[%d]: %s", i, exc
                )
                raise HTTPException(500, f"Image upload failed: {exc}")

    # Resolve meal type
    resolved_meal_type = MealType.OTHER
    if meal_type:
        try:
            resolved_meal_type = MealType(meal_type)
        except ValueError:
            logger.warning(
                "[NUTRITION-ANALYZE] invalid meal_type=%r — falling back to OTHER",
                meal_type,
            )

    # Create event with PROCESSING status
    event = NutritionEvent(
        user_id=user_id,
        event_date=datetime.now(timezone.utc),
        processing_status=ProcessingStatus.PROCESSING,
        processing_started_at=datetime.now(timezone.utc),
        images=image_urls,
        user_instructions=description,
        meal_type=resolved_meal_type,
        logged_via=EventSource.IMAGE if validated_images else EventSource.TEXT,
    )

    repo = NutritionRepository(db)
    event_id = repo.create(event)
    logger.info(
        "[NUTRITION-ANALYZE] ✓ created event_id=%s status=PROCESSING logged_via=%s",
        event_id,
        event.logged_via.value if event.logged_via else None,
    )

    # Enqueue for async processing
    try:
        from calorify.core.queue import SQSClient

        sqs = SQSClient()
        sqs.send_event_job(
            user_id=user_id,
            payload={
                "job_type": "nutrition_analysis",
                "event_id": event_id,
                "user_id": user_id,
                "has_images": bool(image_urls),
            },
        )
        logger.info(
            "[NUTRITION-ANALYZE] ✓ SQS enqueued event_id=%s (async processing)",
            event_id,
        )
    except Exception as exc:
        logger.warning(
            "[NUTRITION-ANALYZE] SQS enqueue failed for event_id=%s, processing inline: %s",
            event_id,
            exc,
        )
        # Fallback: process inline if SQS unavailable
        from calorify.app.nutrition.processor import process_nutrition_event

        try:
            process_nutrition_event(event_id, user_id, db)
            logger.info(
                "[NUTRITION-ANALYZE] ✓ inline processing complete for event_id=%s",
                event_id,
            )
        except Exception as inline_exc:
            logger.exception(
                "[NUTRITION-ANALYZE] inline processing FAILED event_id=%s: %s",
                event_id,
                inline_exc,
            )

    logger.info(
        "[NUTRITION-ANALYZE] RESPOND 202 event_id=%s (client should poll /events/%s/status)",
        event_id,
        event_id,
    )
    return {
        "event_id": event_id,
        "status": "processing",
        "message": "Food analysis started",
    }


@router.get("/events/{event_id}/status", response_model=NutritionEventStatusResponse)
def get_event_status(
    event_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Poll for food analysis completion.

    Returns current status and, when completed, the full nutritional breakdown.
    """
    user_id: str = user["uid"]

    if not ObjectId.is_valid(event_id):
        raise HTTPException(400, "Invalid event_id format")

    doc = db["CalorieEvent"].find_one(
        {"_id": ObjectId(event_id), "user_id": user_id}
    )
    if not doc:
        raise HTTPException(404, "Event not found")

    status = doc.get("processing_status", ProcessingStatus.COMPLETED.value)

    response: dict[str, Any] = {
        "event_id": event_id,
        "status": status,
    }

    if status == ProcessingStatus.COMPLETED.value:
        response["total_calories"] = doc.get("total_calories")
        response["total_protein_g"] = doc.get("total_protein_g")
        response["total_carbs_g"] = doc.get("total_carbs_g")
        response["total_fat_g"] = doc.get("total_fat_g")
        response["meal_name"] = doc.get("meal_name")
        response["meal_type"] = doc.get("meal_type")
        response["foods"] = doc.get("foods", [])
    elif status == ProcessingStatus.FAILED.value:
        response["error"] = doc.get("error_message")

    from calorify.core.utils import serialize_doc
    return serialize_doc(response)
