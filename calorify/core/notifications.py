"""
FCM Notification Service — sends push notifications via Firebase Cloud Messaging.

Uses the Firebase Admin SDK app instance already initialised by ``auth.py``.
Provides a simple ``send_notification()`` function for sending to one or
more device tokens.

Usage::

    from calorify.core.notifications import send_notification

    send_notification(
        tokens=["device_token_1"],
        title="Conversation Processed",
        body="Your workout has been logged — tap to see details",
        data={"conversation_id": "abc123", "type": "post_conversation"},
    )
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class NotificationResult:
    """Result of a batch notification send."""

    success_count: int = 0
    failure_count: int = 0
    invalid_tokens: list[str] = field(default_factory=list)


def send_notification(
    tokens: list[str],
    title: str,
    body: str,
    data: Optional[dict[str, str]] = None,
) -> NotificationResult:
    """Send a push notification to one or more FCM device tokens.

    Uses individual sends (not multicast) to avoid batch failures and
    to identify invalid tokens for cleanup.

    Parameters
    ----------
    tokens:
        List of FCM device tokens to send to.
    title:
        Notification title (shown in notification shade).
    body:
        Notification body text.
    data:
        Optional key-value data payload (all values must be strings).
        Flutter can read this to decide navigation, etc.

    Returns
    -------
    NotificationResult with success/failure counts and invalid tokens.
    """
    if not tokens:
        return NotificationResult()

    # Ensure Firebase Admin SDK is initialised
    _ensure_firebase_initialized()

    from firebase_admin import messaging

    result = NotificationResult()

    for token in tokens:
        try:
            message = messaging.Message(
                notification=messaging.Notification(
                    title=title,
                    body=body,
                ),
                data=data or {},
                token=token,
                # Android: high priority for immediate delivery
                android=messaging.AndroidConfig(
                    priority="high",
                    notification=messaging.AndroidNotification(
                        click_action="FLUTTER_NOTIFICATION_CLICK",
                    ),
                ),
                # iOS: badge + sound
                apns=messaging.APNSConfig(
                    payload=messaging.APNSPayload(
                        aps=messaging.Aps(
                            badge=1,
                            sound="default",
                            content_available=True,
                        ),
                    ),
                ),
            )
            messaging.send(message)
            result.success_count += 1
        except messaging.UnregisteredError:
            # Token is no longer valid — caller should clean it up
            result.failure_count += 1
            result.invalid_tokens.append(token)
            logger.warning("[FCM] Token unregistered: %s...", token[:20])
        except messaging.SenderIdMismatchError:
            result.failure_count += 1
            result.invalid_tokens.append(token)
            logger.warning("[FCM] Sender ID mismatch for token: %s...", token[:20])
        except Exception as exc:
            result.failure_count += 1
            logger.error("[FCM] Failed to send to token %s...: %s", token[:20], exc)

    logger.info(
        "[FCM] Sent: %d success, %d failed, %d invalid tokens",
        result.success_count,
        result.failure_count,
        len(result.invalid_tokens),
    )

    return result


def send_post_conversation_notification(
    tokens: list[str],
    conversation_id: str,
    mode: str,
    events_logged: int,
    modules: list[str],
) -> NotificationResult:
    """Send a notification when post-conversation processing completes.

    Convenience wrapper around ``send_notification`` with a pre-formatted
    message for the post-conversation overlay.
    """
    if not tokens:
        return NotificationResult()

    # Build human-readable body
    if mode == "workout":
        body = f"Your workout has been logged — {events_logged} events captured"
    elif events_logged > 0:
        module_text = ", ".join(modules[:3])
        body = f"Logged: {module_text}" + (f" + {len(modules) - 3} more" if len(modules) > 3 else "")
    else:
        body = "Your conversation has been processed"

    return send_notification(
        tokens=tokens,
        title="CalorifyAI",
        body=body,
        data={
            "type": "post_conversation",
            "conversation_id": conversation_id,
            "mode": mode,
        },
    )


def send_sleep_reminder_notification(
    tokens: list[str],
) -> NotificationResult:
    """Send a morning sleep tracking reminder.

    Triggered by a scheduled job (not yet built). Reminds the user
    to log last night's sleep.
    """
    if not tokens:
        return NotificationResult()

    return send_notification(
        tokens=tokens,
        title="CalorifyAI",
        body="Good morning! How did you sleep last night?",
        data={
            "type": "sleep_reminder",
        },
    )


def send_pattern_detected_notification(
    tokens: list[str],
    pattern_id: str,
    pattern_name: str,
) -> NotificationResult:
    """Send a notification when a new pattern is detected/activated.

    Triggered during post-conversation processing when Flow 2 (Pattern
    Activation) activates a pattern for the user.
    """
    if not tokens:
        return NotificationResult()

    return send_notification(
        tokens=tokens,
        title="CalorifyAI",
        body=f"Pattern detected: {pattern_name}",
        data={
            "type": "pattern_detected",
            "pattern_id": pattern_id,
            "pattern_name": pattern_name,
        },
    )


def _ensure_firebase_initialized() -> None:
    """Ensure the Firebase Admin SDK is initialised.

    Reuses the same app instance created by ``auth.py``. If auth hasn't
    initialised it yet, we trigger initialisation here.
    """
    import firebase_admin

    if firebase_admin._apps:
        return

    # Auth module handles initialisation — delegate to it
    try:
        from calorify.core.auth import FirebaseAuthProvider

        provider = FirebaseAuthProvider()
        provider.initialize()
    except Exception as exc:
        logger.error("[FCM] Failed to initialise Firebase: %s", exc)
        raise
