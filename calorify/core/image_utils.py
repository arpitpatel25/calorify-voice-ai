"""
Image normalization utilities.

Ported from V1's ``src/utils/image_utils.py`` so that every image that enters
the v2 pipeline is guaranteed to be valid JPEG bytes before it is stored in S3
or sent to the vision LLM. V1 relied on this step to shield the OpenAI API from
HEIC/Live-Photo bytes and mislabeled extensions, and we want the same guarantee
here.

The public entry points are:

* ``normalize_image_to_jpeg(content)`` – take raw bytes of an uploaded image
  (any format Pillow can open) and return a ``(jpeg_bytes, stats_dict)`` tuple.
  Always JPEG, always RGB, always re-encoded. Raises on failure — callers
  should catch and translate to an HTTP 400.

* ``process_images_from_request(images)`` – mirrors the v1 helper signature
  so anyone reading the v1 code can find the equivalent here. Takes a
  ``{filename: bytes}`` dict and returns the same dict with every value
  replaced by normalized JPEG bytes.
"""

from __future__ import annotations

import io
import logging
from typing import Any

from PIL import Image

logger = logging.getLogger(__name__)


# Soft cap on the longest edge of the output JPEG — matches v1's ``max_dimension``.
# Anything bigger is downscaled with LANCZOS before the JPEG encode.
MAX_DIMENSION = 1920

# Target file size before we start dropping JPEG quality. Matches v1's
# ``max_file_size`` default (800 KB).
TARGET_MAX_BYTES = 800 * 1024

# JPEG quality bounds for the binary search, same as v1.
MIN_QUALITY = 20
INITIAL_QUALITY = 95


def normalize_image_to_jpeg(
    content: bytes,
    max_bytes: int = TARGET_MAX_BYTES,
    max_dimension: int = MAX_DIMENSION,
) -> tuple[bytes, dict[str, Any]]:
    """Normalize arbitrary image bytes to a compact, well-formed JPEG.

    Steps (from v1):
      1. Open with Pillow — accepts JPEG, PNG, HEIC (when pillow-heif is
         installed), WebP, GIF, BMP, etc.
      2. Convert to RGB (drops alpha, paints it onto white).
      3. Downscale so the longest edge is ``max_dimension`` px if it exceeds.
      4. Save as JPEG. If the encoded size is under ``max_bytes`` we keep the
         initial quality; otherwise we binary-search for the highest quality
         that still fits the budget.

    Returns:
        (jpeg_bytes, stats) where stats contains:
            - original_size
            - final_size
            - original_dimensions (w, h)
            - final_dimensions (w, h)
            - quality
            - mode_before
    """
    original_size = len(content)
    logger.info(
        "[IMAGE-UTILS] normalize START size=%.1fKB", original_size / 1024
    )

    try:
        img = Image.open(io.BytesIO(content))
    except Exception as exc:
        logger.exception(
            "[IMAGE-UTILS] PIL failed to open image bytes: %s", exc
        )
        raise

    mode_before = img.mode

    # Flatten alpha/palette onto white, matching v1's behavior.
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        background = Image.new("RGB", img.size, "white")
        if img.mode == "P":
            img = img.convert("RGBA")
        background.paste(img, mask=img.split()[-1])
        img = background
    elif img.mode != "RGB":
        img = img.convert("RGB")

    original_dimensions = img.size

    # Downscale if the longest edge exceeds max_dimension.
    longest = max(img.size)
    if longest > max_dimension:
        ratio = max_dimension / float(longest)
        new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
        logger.info(
            "[IMAGE-UTILS] resizing %s → %s (longest=%d > %d)",
            original_dimensions,
            new_size,
            longest,
            max_dimension,
        )
        img = img.resize(new_size, Image.Resampling.LANCZOS)

    # First attempt at INITIAL_QUALITY — if it fits, we're done.
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=INITIAL_QUALITY)
    encoded = buf.getvalue()
    chosen_quality = INITIAL_QUALITY

    if len(encoded) > max_bytes:
        # Binary-search for the best quality that fits the budget.
        lo, hi = MIN_QUALITY, INITIAL_QUALITY - 1
        best: bytes | None = None
        best_q = MIN_QUALITY
        while lo <= hi:
            mid = (lo + hi) // 2
            tmp = io.BytesIO()
            img.save(tmp, format="JPEG", quality=mid)
            size = tmp.tell()
            if size <= max_bytes:
                best = tmp.getvalue()
                best_q = mid
                lo = mid + 1
            else:
                hi = mid - 1

        if best is None:
            # Could not meet the budget even at MIN_QUALITY — use MIN_QUALITY
            # output anyway. Still a valid JPEG, which is all we care about for
            # the OpenAI "not a valid image" bug.
            tmp = io.BytesIO()
            img.save(tmp, format="JPEG", quality=MIN_QUALITY)
            encoded = tmp.getvalue()
            chosen_quality = MIN_QUALITY
        else:
            encoded = best
            chosen_quality = best_q

    stats: dict[str, Any] = {
        "original_size": original_size,
        "final_size": len(encoded),
        "original_dimensions": original_dimensions,
        "final_dimensions": img.size,
        "quality": chosen_quality,
        "mode_before": mode_before,
    }
    logger.info(
        "[IMAGE-UTILS] normalize DONE "
        "original=%.1fKB (%s %s) → final=%.1fKB (%s JPEG q=%d)",
        original_size / 1024,
        mode_before,
        original_dimensions,
        len(encoded) / 1024,
        img.size,
        chosen_quality,
    )
    return encoded, stats


def process_images_from_request(
    images: dict[str, bytes],
    max_bytes: int = TARGET_MAX_BYTES,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Normalize a ``{filename: bytes}`` dict in-place. Mirrors v1 signature.

    Every image is forced through ``normalize_image_to_jpeg`` regardless of
    input size — the v1 "skip if already small" shortcut is intentionally
    dropped because the whole point of this helper is to guarantee the output
    is a valid JPEG. A 200 KB HEIC file is still a HEIC file.
    """
    processed: dict[str, bytes] = {}
    total_before = 0
    total_after = 0

    for filename, content in images.items():
        total_before += len(content)
        try:
            jpeg_bytes, _stats = normalize_image_to_jpeg(content, max_bytes=max_bytes)
        except Exception as exc:
            logger.exception(
                "[IMAGE-UTILS] failed to normalize %r: %s", filename, exc
            )
            raise
        processed[filename] = jpeg_bytes
        total_after += len(jpeg_bytes)

    stats = {
        "total_images": len(images),
        "total_size_before": total_before,
        "total_size_after": total_after,
    }
    logger.info(
        "[IMAGE-UTILS] processed %d image(s): %.1fKB → %.1fKB",
        len(images),
        total_before / 1024,
        total_after / 1024,
    )
    return processed, stats
