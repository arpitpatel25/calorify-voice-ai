"""S3 service for image storage — upload, download, and delete."""

from __future__ import annotations

import logging
import uuid
from urllib.parse import urlparse

import boto3

logger = logging.getLogger(__name__)


class S3Service:
    """Simple S3 client for nutrition image storage."""

    def __init__(self, bucket_name: str, region: str = "ap-south-1"):
        self.bucket_name = bucket_name
        self.s3_client = boto3.client("s3", region_name=region)

    def upload_image(
        self,
        image_data: bytes,
        content_type: str = "image/jpeg",
        prefix: str = "nutrition",
    ) -> str:
        """Upload image bytes to S3, return the URL."""
        key = f"{prefix}/{uuid.uuid4().hex}.jpg"
        self.s3_client.put_object(
            Bucket=self.bucket_name,
            Key=key,
            Body=image_data,
            ContentType=content_type,
        )
        url = f"https://{self.bucket_name}.s3.amazonaws.com/{key}"
        logger.info("[S3] Uploaded image: %s", key)
        return url

    def download_image(self, url: str) -> bytes:
        """Download image from S3 URL, return bytes."""
        key = self._extract_key(url)
        response = self.s3_client.get_object(Bucket=self.bucket_name, Key=key)
        return response["Body"].read()

    def delete_image(self, url: str) -> None:
        """Delete image from S3 by URL."""
        key = self._extract_key(url)
        self.s3_client.delete_object(Bucket=self.bucket_name, Key=key)
        logger.info("[S3] Deleted image: %s", key)

    def _extract_key(self, url: str) -> str:
        """Extract S3 object key from URL."""
        parsed = urlparse(url)
        # Remove leading slash from path
        return parsed.path.lstrip("/")
