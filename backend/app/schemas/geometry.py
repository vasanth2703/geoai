"""Strict GeoJSON validation and geodesic/projected geometry helpers."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator
from pyproj import CRS, Geod, Transformer
from shapely.geometry import Point, Polygon, shape
from shapely.ops import transform

from app.config import settings

WGS84_GEOD = Geod(ellps="WGS84")


def utm_epsg_for_lon_lat(lon: float, lat: float) -> int:
    """Compute the appropriate WGS84 UTM EPSG code for any lon/lat."""
    zone = int(math.floor((lon + 180.0) / 6.0) + 1)
    return (32600 if lat >= 0 else 32700) + zone


def geodesic_circle_polygon(lon: float, lat: float, radius_m: float, steps: int = 64) -> Polygon:
    """Construct an accurate geodesic circle polygon in WGS84 (EPSG:4326)."""
    if radius_m <= 0:
        raise ValueError("radius_m must be positive.")
    ring: list[tuple[float, float]] = []
    for i in range(steps):
        az = (360.0 * i) / steps
        end_lon, end_lat, _ = WGS84_GEOD.fwd(lon, lat, az, radius_m)
        ring.append((end_lon, end_lat))
    ring.append(ring[0])
    return Polygon(ring)


def project_to_utm(geom: Any) -> tuple[Any, int]:
    """Reproject a Shapely geometry from EPSG:4326 to its local metric UTM CRS."""
    centroid = geom.centroid
    epsg = utm_epsg_for_lon_lat(centroid.x, centroid.y)
    transformer = Transformer.from_crs(CRS.from_epsg(4326), CRS.from_epsg(epsg), always_xy=True)
    return transform(transformer.transform, geom), epsg


def geodesic_area_and_perimeter(geom: Any) -> tuple[float, float]:
    """Return (area_m2, perimeter_m) using WGS84 geodesic calculation."""
    if geom.geom_type == "Point":
        return 0.0, 0.0
    area_m2, perimeter_m = WGS84_GEOD.geometry_area_perimeter(geom)
    return abs(float(area_m2)), abs(float(perimeter_m))


class GeoJSONGeometry(BaseModel):
    """Validated WGS84 GeoJSON geometry payload."""

    type: Literal["Point", "Polygon", "MultiPolygon"]
    coordinates: Any

    @model_validator(mode="after")
    def validate_geometry(self) -> "GeoJSONGeometry":
        try:
            geom = shape({"type": self.type, "coordinates": self.coordinates})
        except Exception as exc:
            raise ValueError(f"Invalid GeoJSON geometry: {exc}") from exc

        if geom.is_empty or not geom.is_valid:
            raise ValueError("Geometry must be non-empty and topologically valid.")

        minx, miny, maxx, maxy = geom.bounds
        if not (-180.0 <= minx <= 180.0 and -180.0 <= maxx <= 180.0 and -90.0 <= miny <= 90.0 and -90.0 <= maxy <= 90.0):
            raise ValueError("Coordinates must be valid WGS84 longitude/latitude (EPSG:4326).")

        if self.type == "Polygon":
            vertex_count = len(geom.exterior.coords)
            if vertex_count > settings.max_polygon_vertices:
                raise ValueError(
                    f"Polygon has {vertex_count} vertices; limit is {settings.max_polygon_vertices}."
                )

        area_m2, _ = geodesic_area_and_perimeter(geom)
        area_km2 = area_m2 / 1_000_000.0
        if area_km2 > settings.max_analysis_area_km2:
            raise ValueError(
                f"Selected area ({area_km2:.2f} km²) exceeds limit of {settings.max_analysis_area_km2:.1f} km²."
            )
        return self


class GeometrySelection(BaseModel):
    """Normalized geometry selection sent by the frontend."""

    geometry: GeoJSONGeometry
    radius_m: float = Field(default=1000.0, ge=50.0, le=10000.0)
    selection_mode: Literal["point", "circle", "polygon"] = "point"
    label: str | None = Field(default=None, max_length=120)

    def to_analysis_polygon(self) -> Polygon:
        """Convert point+radius or polygon selection into an accurate WGS84 polygon."""
        geom = shape(self.geometry.model_dump())
        if geom.geom_type == "Point":
            return geodesic_circle_polygon(geom.x, geom.y, self.radius_m)
        if geom.geom_type == "Polygon":
            area_m2, _ = geodesic_area_and_perimeter(geom)
            if area_m2 / 1_000_000.0 > settings.max_analysis_area_km2:
                raise ValueError(f"Polygon exceeds max area of {settings.max_analysis_area_km2} km².")
            return geom
        # MultiPolygon fallback: take convex hull or largest polygon
        largest = max(geom.geoms, key=lambda g: g.area)
        return largest

    def centroid_lon_lat(self) -> tuple[float, float]:
        geom = shape(self.geometry.model_dump())
        c = geom.centroid
        return float(c.x), float(c.y)
