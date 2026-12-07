"""Neon Object Storage (S3-compatible, path-style SigV4) client for reports and artifacts."""

from __future__ import annotations

import json
from typing import Any

import boto3
from botocore.config import Config

from app.config import settings


def _s3_client():
    if not settings.object_storage_configured:
        raise RuntimeError("Neon Object Storage AWS_* variables are not configured.")
    return boto3.client(
        "s3",
        endpoint_url=settings.aws_endpoint_url_s3,
        region_name=settings.aws_region,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def upload_report_pdf(analysis_id: str, pdf_bytes: bytes) -> dict[str, Any]:
    """Upload generated PDF report to Neon Object Storage bucket and return presigned URL."""
    client = _s3_client()
    key = f"reports/{analysis_id}.pdf"
    client.put_object(
        Bucket=settings.neon_storage_bucket,
        Key=key,
        Body=pdf_bytes,
        ContentType="application/pdf",
    )
    presigned_url = client.generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.neon_storage_bucket, "Key": key},
        ExpiresIn=3600,
    )
    return {"bucket": settings.neon_storage_bucket, "key": key, "presigned_url": presigned_url}


def upload_json_artifact(key: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Upload GeoJSON or analysis JSON artifact to Neon Object Storage."""
    client = _s3_client()
    client.put_object(
        Bucket=settings.neon_storage_bucket,
        Key=key,
        Body=json.dumps(payload, default=str).encode("utf-8"),
        ContentType="application/json",
    )
    presigned_url = client.generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.neon_storage_bucket, "Key": key},
        ExpiresIn=3600,
    )
    return {"bucket": settings.neon_storage_bucket, "key": key, "presigned_url": presigned_url}


def check_object_storage() -> dict[str, Any]:
    """Verify live read/list access against the configured Neon Object Storage bucket."""
    if not settings.object_storage_configured:
        return {"ok": False, "detail": "Object storage environment variables missing."}
    try:
        client = _s3_client()
        resp = client.list_objects_v2(Bucket=settings.neon_storage_bucket, MaxKeys=5)
        return {
            "ok": True,
            "bucket": settings.neon_storage_bucket,
            "key_count": resp.get("KeyCount", 0),
        }
    except Exception as exc:
        return {"ok": False, "bucket": settings.neon_storage_bucket, "detail": str(exc)}
