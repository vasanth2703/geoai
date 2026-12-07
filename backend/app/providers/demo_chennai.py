"""Clearly labelled DEMONSTRATION MODE dataset for South Chennai (Medavakkam - Pallikaranai - Sholinganallur)."""

from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np
from shapely.geometry import LineString, Point, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry

from app.providers.base import RasterProviderResult, VectorDataProvider, VectorProviderResult
from app.schemas.analysis import DataProvenance

# Representative South Chennai anchor features (illustrative coordinates in Medavakkam-Pallikaranai-Sholinganallur)
CHENNAI_LANDMARKS = [
    {"name": "Pallikaranai Marsh Pocket (Illustrative)", "category": "waterbody", "lon": 80.2145, "lat": 12.9360, "r_lon": 0.011, "r_lat": 0.009},
    {"name": "Perumbakkam Lake Zone (Illustrative)", "category": "waterbody", "lon": 80.1935, "lat": 12.9055, "r_lon": 0.006, "r_lat": 0.005},
    {"name": "Medavakkam Tank Buffer (Illustrative)", "category": "waterbody", "lon": 80.1840, "lat": 12.9195, "r_lon": 0.0045, "r_lat": 0.0038},
]

DEMO_AMENITIES = [
    {"name": "Medavakkam Govt High School (Demo)", "category": "school", "lon": 80.1905, "lat": 12.9182},
    {"name": "Velachery Main Rd Primary School (Demo)", "category": "school", "lon": 80.1980, "lat": 12.9275},
    {"name": "Perumbakkam Public School (Demo)", "category": "school", "lon": 80.1995, "lat": 12.9040},
    {"name": "Sholinganallur Academy (Demo)", "category": "school", "lon": 80.2270, "lat": 12.9012},
    {"name": "Pallikaranai Health Centre (Demo)", "category": "hospital", "lon": 80.2055, "lat": 12.9330},
    {"name": "Medavakkam Multi-Specialty Clinic (Demo)", "category": "hospital", "lon": 80.1922, "lat": 12.9165},
    {"name": "Sholinganallur Care Hospital (Demo)", "category": "hospital", "lon": 80.2255, "lat": 12.8995},
    {"name": "Medavakkam Junction Pharmacy (Demo)", "category": "pharmacy", "lon": 80.1912, "lat": 12.9171},
    {"name": "Perumbakkam MedPlus Demo", "category": "pharmacy", "lon": 80.1965, "lat": 12.9032},
    {"name": "Sholinganallur OMR Pharmacy (Demo)", "category": "pharmacy", "lon": 80.2278, "lat": 12.9025},
    {"name": "Medavakkam Fresh Mart (Demo)", "category": "shop", "lon": 80.1890, "lat": 12.9150},
    {"name": "Perumbakkam Corner Grocery (Demo)", "category": "shop", "lon": 80.1950, "lat": 12.9068},
    {"name": "Sholinganallur Superstore (Demo)", "category": "shop", "lon": 80.2262, "lat": 12.9040},
    {"name": "Medavakkam Bus Terminus (Demo)", "category": "transit", "lon": 80.1918, "lat": 12.9178},
    {"name": "Sholinganallur Junction Stop (Demo)", "category": "transit", "lon": 80.2280, "lat": 12.9010},
]

DEMO_ROADS = [
    ("Velachery-Tambaram Main Rd (Demo)", "primary", [(80.175, 12.919), (80.192, 12.918), (80.206, 12.932), (80.218, 12.950)]),
    ("Medavakkam-Sholinganallur Rd (Demo)", "secondary", [(80.192, 12.918), (80.205, 12.910), (80.219, 12.904), (80.232, 12.900)]),
    ("Perumbakkam Main Rd (Demo)", "secondary", [(80.188, 12.912), (80.196, 12.904), (80.208, 12.898), (80.222, 12.894)]),
    ("OMR IT Corridor (Demo)", "trunk", [(80.231, 12.950), (80.229, 12.925), (80.228, 12.901), (80.227, 12.880)]),
    ("Pallikaranai Link Rd (Demo)", "tertiary", [(80.197, 12.936), (80.208, 12.929), (80.220, 12.924)]),
]


def _seed_from_geom(geom: BaseGeometry) -> int:
    digest = hashlib.md5(geom.wkt.encode("utf-8")).hexdigest()[:8]
    return int(digest, 16)


class DemoChennaiVectorProvider(VectorDataProvider):
    """Generates deterministic, explicitly labelled demonstration vector features."""

    def fetch_region_vectors(self, polygon_wgs84: BaseGeometry) -> VectorProviderResult:
        minx, miny, maxx, maxy = polygon_wgs84.bounds
        rng = np.random.default_rng(_seed_from_geom(polygon_wgs84))

        waterbodies: list[dict[str, Any]] = []
        for idx, wb in enumerate(CHENNAI_LANDMARKS):
            pts = []
            for a in range(16):
                ang = (2 * math.pi * a) / 16
                pts.append((wb["lon"] + wb["r_lon"] * math.cos(ang), wb["lat"] + wb["r_lat"] * math.sin(ang)))
            pts.append(pts[0])
            poly = Polygon(pts)
            waterbodies.append(
                {
                    "type": "Feature",
                    "properties": {"id": f"demo_wb_{idx}", "name": wb["name"], "water_type": "marsh_or_tank", "source": "DEMONSTRATION"},
                    "geometry": mapping(poly),
                }
            )

        # Deterministic synthetic residential/commercial footprints within polygon bounds (outside waterbodies)
        buildings: list[dict[str, Any]] = []
        target_samples = 180
        wb_shapes = [shape(w["geometry"]) for w in waterbodies]
        for i in range(target_samples):
            lon = float(rng.uniform(minx, maxx))
            lat = float(rng.uniform(miny, maxy))
            pt = Point(lon, lat)
            if not polygon_wgs84.contains(pt):
                continue
            if any(w.contains(pt) for w in wb_shapes):
                continue
            dx = float(rng.uniform(0.00008, 0.00018))
            dy = float(rng.uniform(0.00008, 0.00016))
            b_poly = Polygon([(lon, lat), (lon + dx, lat), (lon + dx, lat + dy), (lon, lat + dy), (lon, lat)])
            buildings.append(
                {
                    "type": "Feature",
                    "properties": {"id": f"demo_bldg_{i}", "source": "DEMONSTRATION_SYNTHETIC"},
                    "geometry": mapping(b_poly),
                }
            )

        amenities: list[dict[str, Any]] = []
        for idx, item in enumerate(DEMO_AMENITIES):
            pt = Point(item["lon"], item["lat"])
            if polygon_wgs84.buffer(0.015).contains(pt):
                amenities.append(
                    {
                        "type": "Feature",
                        "properties": {
                            "id": f"demo_poi_{idx}",
                            "name": item["name"],
                            "category": item["category"],
                            "source": "DEMONSTRATION",
                        },
                        "geometry": mapping(pt),
                    }
                )

        roads: list[dict[str, Any]] = []
        for idx, (rname, rtype, coords) in enumerate(DEMO_ROADS):
            line = LineString(coords)
            if polygon_wgs84.buffer(0.015).intersects(line):
                roads.append(
                    {
                        "type": "Feature",
                        "properties": {"id": f"demo_road_{idx}", "name": rname, "highway": rtype, "source": "DEMONSTRATION"},
                        "geometry": mapping(line),
                    }
                )

        prov = DataProvenance(
            source="GeoAI Chennai Demonstration Vector Dataset (Illustrative)",
            observation_period="Illustrative static snapshot (non-live)",
            geographic_coverage="South Chennai (Medavakkam–Pallikaranai–Sholinganallur)",
            method="Deterministic synthetic footprints + representative landmark vectors",
            confidence_or_limitation="DEMONSTRATION MODE: Illustrative sample data only; not real-world ground truth.",
            mode="DEMONSTRATION",
        )
        return VectorProviderResult(
            buildings=buildings,
            roads=roads,
            amenities=amenities,
            waterbodies=waterbodies,
            provenance=prov,
        )


class DemoChennaiSatelliteProvider:
    """Produces explicitly labelled illustrative raster bands for Chennai demonstration mode."""

    def fetch_demo_rasters(
        self, polygon_wgs84: BaseGeometry, start_year: int = 2018, end_year: int = 2025, grid_size: int = 64
    ) -> RasterProviderResult:
        minx, miny, maxx, maxy = polygon_wgs84.bounds
        xs = np.linspace(minx, maxx, grid_size)
        ys = np.linspace(maxy, miny, grid_size)
        lon_grid, lat_grid = np.meshgrid(xs, ys)

        # Synthetic elevation: low near Pallikaranai marsh (80.2145, 12.9360), gently rising west/east
        dist_marsh = np.sqrt(((lon_grid - 80.2145) * 111000.0) ** 2 + ((lat_grid - 12.9360) * 111000.0) ** 2)
        dist_perumbakkam = np.sqrt(((lon_grid - 80.1935) * 111000.0) ** 2 + ((lat_grid - 12.9055) * 111000.0) ** 2)

        elevation_m = np.clip(2.0 + 0.0028 * np.minimum(dist_marsh, dist_perumbakkam), 1.2, 22.0).astype(np.float32)

        # Synthetic water masks for start_year (larger historical marsh) vs end_year (shrunk water, increased built-up)
        water_prob_start = np.exp(-((dist_marsh / 1350.0) ** 2)) + 0.85 * np.exp(-((dist_perumbakkam / 750.0) ** 2))
        water_prob_end = 0.78 * np.exp(-((dist_marsh / 980.0) ** 2)) + 0.70 * np.exp(-((dist_perumbakkam / 560.0) ** 2))

        water_prob_start = np.clip(water_prob_start, 0.0, 1.0).astype(np.float32)
        water_prob_end = np.clip(water_prob_end, 0.0, 1.0).astype(np.float32)

        # Synthetic NDVI & NDBI patterns
        ndvi_start = np.clip(0.55 - 0.35 * water_prob_start - 0.12 * ((lat_grid - 12.915) * 80.0) ** 2, -0.2, 0.85).astype(np.float32)
        ndvi_end = np.clip(ndvi_start - 0.14 * (1.0 - water_prob_end), -0.2, 0.85).astype(np.float32)

        ndbi_start = np.clip(0.15 - 0.35 * ndvi_start - 0.25 * water_prob_start, -0.5, 0.7).astype(np.float32)
        ndbi_end = np.clip(ndbi_start + 0.18 * (water_prob_start > 0.35).astype(np.float32) + 0.10, -0.5, 0.8).astype(np.float32)

        # Synthetic SAR backscatter proxy (low dB over smooth water / flooded depressions)
        sar_vv_db = np.clip(-9.5 - 8.5 * water_prob_end - 2.0 * (elevation_m < 4.5), -24.0, -4.0).astype(np.float32)

        prov = DataProvenance(
            source="GeoAI Chennai Demonstration Raster Cube (Illustrative)",
            observation_period=f"{start_year} vs {end_year} (Illustrative)",
            geographic_coverage="Selected South Chennai AOI",
            method="Synthetic elevation + spectral/SAR demonstration grids",
            confidence_or_limitation="DEMONSTRATION MODE: Illustrative synthetic raster cube; not satellite measurement.",
            mode="DEMONSTRATION",
        )
        return RasterProviderResult(
            available=True,
            bands={
                "lon_grid": lon_grid,
                "lat_grid": lat_grid,
                "elevation_m": elevation_m,
                "water_prob_start": water_prob_start,
                "water_prob_end": water_prob_end,
                "ndvi_start": ndvi_start,
                "ndvi_end": ndvi_end,
                "ndbi_start": ndbi_start,
                "ndbi_end": ndbi_end,
                "sar_vv_db": sar_vv_db,
            },
            transform={"minx": minx, "miny": miny, "maxx": maxx, "maxy": maxy, "grid_size": grid_size},
            crs_epsg=4326,
            provenance=prov,
        )
