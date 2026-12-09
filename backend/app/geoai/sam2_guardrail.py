"""Strict client-owned imagery provenance guardrail for future SAM 2 GeoTIFF pipelines."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Literal

import rasterio
from pydantic import BaseModel, Field

from app.geoai.compliance import (
    ComplianceViolationError,
    assert_not_restricted_basemap_source,
    scan_metadata_for_restricted_vendors,
)


class ClientGeoTIFFValidationRequest(BaseModel):
    """Mandatory client ownership contract required before any SAM 2 GeoTIFF processing."""

    ownership_attestation: Literal["CLIENT_OWNED"]
    attestation_accepted: bool = Field(
        description="Explicit user confirmation that the GeoTIFF is owned or directly licensed by the client."
    )
    owner_organization: str = Field(..., min_length=2, max_length=160)
    capture_source: Literal["drone_orthophoto", "client_aerial_survey", "licensed_private_geotiff"]
    geotiff_path: str | None = Field(default=None, description="Local GeoTIFF path inside authorized upload/workspace.")
    s3_object_key: str | None = Field(default=None, description="Private Neon Object Storage key for client GeoTIFF.")
    notes: str | None = Field(default=None, max_length=500)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_client_geotiff_request(req: ClientGeoTIFFValidationRequest) -> dict[str, Any]:
    """
    Validate that a SAM 2 GeoTIFF input is strictly client-owned, local/private-bucket resident,
    validly georeferenced, and free of commercial basemap vendor markers.
    """
    if req.ownership_attestation != "CLIENT_OWNED" or not req.attestation_accepted:
        raise ComplianceViolationError(
            "SAM 2 GeoTIFF guardrail blocked execution: explicit CLIENT_OWNED attestation_accepted=true is required."
        )

    source_ref = (req.geotiff_path or req.s3_object_key or "").strip()
    if not source_ref:
        raise ComplianceViolationError(
            "SAM 2 GeoTIFF guardrail blocked execution: supply a local GeoTIFF path or private Neon Object Storage key."
        )

    # Never allow HTTP(S) URLs, S3 public basemap paths, or XYZ tile templates
    lowered = source_ref.lower()
    if lowered.startswith(("http://", "https://", "abfs://", "gs://")):
        assert_not_restricted_basemap_source(source_ref)
        raise ComplianceViolationError(
            "SAM 2 GeoTIFF guardrail blocked execution: external remote URLs are disabled. "
            "Upload client-owned GeoTIFFs locally or via private Neon Object Storage."
        )
    assert_not_restricted_basemap_source(source_ref)

    if req.s3_object_key and not req.geotiff_path:
        key_clean = req.s3_object_key.strip().lstrip("/")
        if not key_clean.lower().endswith((".tif", ".tiff")):
            raise ComplianceViolationError("Private object storage key must reference a .tif or .tiff GeoTIFF file.")
        return {
            "compliant": True,
            "verified_mode": "private_object_storage_key",
            "source_ref": key_clean,
            "owner_organization": req.owner_organization.strip(),
            "capture_source": req.capture_source,
            "sha256": None,
            "crs": None,
            "bounds": None,
            "sam2_execution_enabled": False,
        }

    path = Path(req.geotiff_path or "").resolve()
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Client GeoTIFF not found at '{path}'.")
    if path.suffix.lower() not in {".tif", ".tiff"}:
        raise ComplianceViolationError("SAM 2 pipeline accepts strictly georeferenced .tif / .tiff GeoTIFF files.")

    with rasterio.open(path) as src:
        if src.crs is None:
            raise ComplianceViolationError(
                "GeoTIFF missing embedded CRS metadata; unreferenced web screenshots or tile exports are rejected."
            )
        if src.width <= 0 or src.height <= 0:
            raise ComplianceViolationError("GeoTIFF has invalid raster dimensions.")
        all_tags = dict(src.tags())
        for band_idx in range(1, min(src.count, 4) + 1):
            all_tags.update({f"b{band_idx}_{k}": v for k, v in src.tags(band_idx).items()})
        vendor_hit = scan_metadata_for_restricted_vendors(all_tags)
        if vendor_hit:
            raise ComplianceViolationError(
                f"GeoTIFF metadata contains restricted basemap vendor marker ('{vendor_hit}'). "
                "Commercial basemap exports cannot enter the SAM 2 pipeline."
            )
        bounds = [round(float(x), 6) for x in src.bounds]
        crs_str = str(src.crs)
        res = [round(float(abs(src.res[0])), 4), round(float(abs(src.res[1])), 4)]
        dims = [int(src.width), int(src.height)]

    return {
        "compliant": True,
        "verified_mode": "local_client_geotiff",
        "source_ref": str(path),
        "owner_organization": req.owner_organization.strip(),
        "capture_source": req.capture_source,
        "sha256": _sha256_file(path),
        "crs": crs_str,
        "resolution": res,
        "dimensions": dims,
        "bounds": bounds,
        "sam2_execution_enabled": False,
    }
