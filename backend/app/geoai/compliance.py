"""Compliance guardrails locking commercial basemaps to UI display only."""

from __future__ import annotations

import re

RESTRICTED_BASEMAP_DOMAINS = (
    "arcgisonline.com",
    "services.arcgisonline.com",
    "server.arcgisonline.com",
    "tile.openstreetmap.org",
    "a.tile.openstreetmap.org",
    "b.tile.openstreetmap.org",
    "c.tile.openstreetmap.org",
    "maps.googleapis.com",
    "mt0.google.com",
    "mt1.google.com",
    "mt2.google.com",
    "mt3.google.com",
    "khms0.google.com",
    "khms1.google.com",
    "ecn.t0.tiles.virtualearth.net",
    "tiles.virtualearth.net",
    "api.mapbox.com",
    "tiles.mapbox.com",
)

RESTRICTED_VENDOR_KEYWORDS = (
    "esri",
    "arcgisonline",
    "world_imagery",
    "google maps",
    "google earth",
    "bing maps",
    "virtualearth",
    "mapbox",
    "maxar",
    "digitalglobe",
    "earthstar geographics",
)

_XYZ_TILE_PATTERN = re.compile(r"\{z\}|\{x\}|\{y\}|/tile/\d+/\d+/\d+", re.IGNORECASE)


class ComplianceViolationError(PermissionError):
    """Raised when an operation attempts restricted basemap ingestion or non-client imagery."""


def assert_not_restricted_basemap_source(source_ref: str) -> None:
    """Reject any backend ingestion/ML request targeting visual-only commercial or OSM basemap tiles."""
    normalized = (source_ref or "").strip().lower()
    if not normalized:
        return
    for domain in RESTRICTED_BASEMAP_DOMAINS:
        if domain in normalized:
            raise ComplianceViolationError(
                f"Blocked by basemap compliance policy: '{domain}' is restricted strictly to UI visual display "
                "and cannot be scraped, cached offline, or ingested into GeoAI/SAM 2 pipelines."
            )
    if _XYZ_TILE_PATTERN.search(normalized):
        raise ComplianceViolationError(
            "Blocked by basemap compliance policy: XYZ/TMS web map tile templates/URLs cannot be ingested "
            "into GeoAI/SAM 2 pipelines."
        )


def scan_metadata_for_restricted_vendors(tags: dict[str, str] | None) -> str | None:
    """Return the first restricted vendor marker found in raster metadata tags, if any."""
    if not tags:
        return None
    joined = " | ".join(f"{k}={v}" for k, v in tags.items()).lower()
    for kw in RESTRICTED_VENDOR_KEYWORDS:
        if kw in joined:
            return kw
    return None
