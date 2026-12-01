"""
SQS FIFO queue client for CalorifyAI background processing.

All four queues use ``MessageGroupId = user_id`` for per-user serialisation,
guaranteeing that messages for the same user are processed one at a time
and in order.

Queue names (from SYSTEM_DESIGN.md):
    calorify-events-{stage}.fifo   — post-conversation event processing
    calorify-nightly-{stage}.fifo  — nightly baseline recalculation
    calorify-patterns-{stage}.fifo — weekly pattern discovery
    calorify-reports-{stage}.fifo  — weekly report generation
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

import boto3
from botocore.exceptions import ClientError

from calorify.core.config import settings
from calorify.core.exceptions import QueueError

logger = logging.getLogger(__name__)


class SQSClient:
    """Thin wrapper around boto3 SQS for FIFO message sending."""

    def __init__(self) -> None:
        self._client = None

    @property
    def client(self):
        """Lazy-initialised boto3 SQS client."""
        if self._client is None:
            self._client = boto3.client("sqs", region_name=settings.MY_AWS_REGION)
        return self._client

    # ------------------------------------------------------------------
    # Core send
    # ------------------------------------------------------------------

    def send_message(
        self,
        queue_url: str,
        message_body: dict[str, Any],
        message_group_id: str,
        message_deduplication_id: str | None = None,
    ) -> str:
        """Send a single message to an SQS FIFO queue.

        Returns the SQS MessageId on success.
        """
        if not queue_url:
            raise QueueError(
                operation="send_message",
                message="Queue URL is not configured",
            )

        body_str = json.dumps(message_body, default=str)

        # Auto-generate dedup ID from body hash if not provided
        dedup_id = message_deduplication_id or hashlib.sha256(
            f"{message_group_id}:{body_str}".encode()
        ).hexdigest()

        try:
            response = self.client.send_message(
                QueueUrl=queue_url,
                MessageBody=body_str,
                MessageGroupId=message_group_id,
                MessageDeduplicationId=dedup_id,
            )
            message_id = response["MessageId"]
            logger.info(
                "Sent SQS message %s to group %s",
                message_id,
                message_group_id,
            )
            return message_id
        except ClientError as exc:
            logger.error("SQS send_message failed: %s", exc)
            raise QueueError(
                operation="send_message",
                message=f"Failed to send message to {queue_url}",
                details={"error": str(exc), "group_id": message_group_id},
            ) from exc

    # ------------------------------------------------------------------
    # Convenience methods per queue type
    # ------------------------------------------------------------------

    def send_event_job(self, user_id: str, payload: dict[str, Any]) -> str:
        """Enqueue an event processing job."""
        return self.send_message(
            queue_url=settings.EVENT_QUEUE_URL,
            message_body=payload,
            message_group_id=user_id,
        )

    def send_pattern_job(self, user_id: str, payload: dict[str, Any]) -> str:
        """Enqueue a pattern discovery job."""
        return self.send_message(
            queue_url=settings.PATTERN_QUEUE_URL,
            message_body=payload,
            message_group_id=user_id,
        )

    def send_nightly_job(self, user_id: str, payload: dict[str, Any]) -> str:
        """Enqueue a nightly recalculation job."""
        return self.send_message(
            queue_url=settings.NIGHTLY_QUEUE_URL,
            message_body=payload,
            message_group_id=user_id,
        )

    def send_report_job(self, user_id: str, payload: dict[str, Any]) -> str:
        """Enqueue a report generation job."""
        return self.send_message(
            queue_url=settings.REPORT_QUEUE_URL,
            message_body=payload,
            message_group_id=user_id,
        )
