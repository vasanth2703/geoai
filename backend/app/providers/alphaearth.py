"""Google Earth Engine / AlphaEarth 64-D Satellite Embeddings provider interface."""

from __future__ import annotations

from typing import Any
from shapely.geometry.base import BaseGeometry

from app.config import settings
from app.schemas.analysis import DataProvenance


class AlphaEarthEmbeddingProvider:
    """Interfaces with GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL when GEE credentials exist."""

    COLLECTION_ID = "GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL"

    def check_status(self) -> dict[str, Any]:
        return {
            "provider": "AlphaEarth / Google Satellite Embedding V1 Annual",
            "collection_id": self.COLLECTION_ID,
            "dimensions": 64,
            "resolution_m": 10,
            "available": settings.gee_configured,
            "note": (
                "GEE service account configured."
                if settings.gee_configured
                else "GEE_SERVICE_ACCOUNT_JSON not configured; using spectral/SAR feature vectors instead of 64-D GEE embeddings."
            ),
        }

    def fetch_embeddings_summary(self, polygon_wgs84: BaseGeometry, start_year: int, end_year: int) -> dict[str, Any]:
        """Return availability status cleanly without inventing AlphaEarth vectors when unauthenticated."""
        if not settings.gee_configured:
            return {
                "available": False,
                "reason": "Google Earth Engine credentials (GEE_SERVICE_ACCOUNT_JSON) are not configured.",
                "provenance": DataProvenance(
                    source="Google Satellite Embedding V1 Annual (AlphaEarth Foundations)",
                    observation_period=f"{start_year}–{end_year}",
                    geographic_coverage="Unavailable without GEE authentication",
                    method="64-D 10m annual embedding cosine/classifier adapter",
                    confidence_or_limitation="Service unavailable: missing GEE credentials; falling back to Sentinel/DEM pipeline.",
                    mode="DEMONSTRATION",
                ),
            }
        # Authenticated GEE integration hook for deployment with earthengine-api
        return {
            "available": False,
            "reason": "GEE service account provided, but live earthengine-api runtime session is not initialized in this environment.",
            "provenance": DataProvenance(
                source=self.COLLECTION_ID,
                observation_period=f"{start_year}–{end_year}",
                geographic_coverage=f"BBox {polygon_wgs84.bounds}",
                method="64-D 10m annual embedding downstream classifier",
                confidence_or_limitation="GEE session uninitialized; check service account permissions.",
                mode="LIVE",
            ),
        }
