"""Abstract provider interfaces for modular vector and raster data access."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any
from shapely.geometry.base import BaseGeometry

from app.schemas.analysis import DataProvenance


class VectorProviderResult:
    """Container for retrieved vector features and mandatory provenance."""

    def __init__(
        self,
        buildings: list[dict[str, Any]],
        roads: list[dict[str, Any]],
        amenities: list[dict[str, Any]],
        waterbodies: list[dict[str, Any]],
        provenance: DataProvenance,
    ) -> None:
        self.buildings = buildings
        self.roads = roads
        self.amenities = amenities
        self.waterbodies = waterbodies
        self.provenance = provenance


class RasterProviderResult:
    """Container for retrieved raster arrays, metadata, and provenance."""

    def __init__(
        self,
        available: bool,
        bands: dict[str, Any],
        transform: Any,
        crs_epsg: int,
        provenance: DataProvenance,
        error: str | None = None,
    ) -> None:
        self.available = available
        self.bands = bands
        self.transform = transform
        self.crs_epsg = crs_epsg
        self.provenance = provenance
        self.error = error


class VectorDataProvider(ABC):
    @abstractmethod
    def fetch_region_vectors(self, polygon_wgs84: BaseGeometry) -> VectorProviderResult:
        """Fetch buildings, roads, amenities, and waterbodies intersecting polygon_wgs84."""


class SatelliteDataProvider(ABC):
    @abstractmethod
    def fetch_optical_and_terrain(
        self, polygon_wgs84: BaseGeometry, start_year: int, end_year: int
    ) -> RasterProviderResult:
        """Fetch optical, SAR, or DEM layers covering polygon_wgs84."""
