"""Reusable geospatial analysis functions using projected UTM/geodesic math (never naive degrees)."""

from __future__ import annotations

import base64
import io
from datetime import datetime, timezone
from typing import Any

import numpy as np
from PIL import Image
from pyproj import CRS, Transformer
from shapely.geometry import mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform

from app.geoai.buildings import infer_buildings_in_aoi
from app.geoai.change_detection import infer_temporal_change
from app.geoai.flood import infer_flood_exposure
from app.geoai.landcover import infer_landcover
from app.geoai.landslide import infer_landslide_susceptibility
from app.geoai.waterbody import infer_waterbodies
from app.providers.base import RasterProviderResult
from app.schemas.analysis import DataProvenance, MapOverlayLayer
from app.schemas.geometry import geodesic_area_and_perimeter, project_to_utm


def calculate_geometry_area(geom_wgs84: BaseGeometry) -> dict[str, Any]:
    """1. Compute geodesic and UTM area/perimeter for a WGS84 geometry."""
    area_m2, perim_m = geodesic_area_and_perimeter(geom_wgs84)
    geom_utm, epsg = project_to_utm(geom_wgs84)
    return {
        "analysis": "geometry_area",
        "area_m2": round(area_m2, 2),
        "area_km2": round(area_m2 / 1_000_000.0, 4),
        "area_hectares": round(area_m2 / 10_000.0, 2),
        "perimeter_m": round(perim_m, 2),
        "utm_epsg": epsg,
        "utm_area_km2": round(float(geom_utm.area) / 1_000_000.0, 4),
    }


def create_buffer(geom_wgs84: BaseGeometry, radius_m: float) -> BaseGeometry:
    """2. Create an accurate metric buffer using the local UTM CRS, returning WGS84."""
    if radius_m <= 0:
        raise ValueError("radius_m must be > 0")
    geom_utm, epsg = project_to_utm(geom_wgs84)
    buffered_utm = geom_utm.buffer(radius_m, resolution=32)
    inv = Transformer.from_crs(CRS.from_epsg(epsg), CRS.from_epsg(4326), always_xy=True)
    return transform(inv.transform, buffered_utm)


def count_buildings(
    aoi_wgs84: BaseGeometry,
    osm_buildings: list[dict[str, Any]],
    overture_buildings: list[dict[str, Any]] | None = None,
    ms_buildings: list[dict[str, Any]] | None = None,
    ndbi: np.ndarray | None = None,
) -> dict[str, Any]:
    """3. Count deduplicated building footprints within the AOI."""
    res = infer_buildings_in_aoi(aoi_wgs84, osm_buildings, overture_buildings or [], ms_buildings=ms_buildings or [], ndbi=ndbi)
    return {
        "analysis": "building_count",
        "count": res["building_count"],
        "total_building_area_m2": res["total_building_area_m2"],
        "source_contributions": res["source_contributions"],
        "satellite_ndbi_built_proxy_pct": res["satellite_ndbi_built_proxy_pct"],
        "features": res["features"],
    }


def calculate_building_density(
    aoi_wgs84: BaseGeometry,
    osm_buildings: list[dict[str, Any]],
    overture_buildings: list[dict[str, Any]] | None = None,
    ms_buildings: list[dict[str, Any]] | None = None,
    ndbi: np.ndarray | None = None,
    source_label: str = "OpenStreetMap",
    data_timestamp: str | None = None,
) -> dict[str, Any]:
    """4. Calculate building density (buildings/km²) and built-up footprint coverage."""
    res = infer_buildings_in_aoi(aoi_wgs84, osm_buildings, overture_buildings or [], ms_buildings=ms_buildings or [], ndbi=ndbi)
    return {
        "analysis": "building_density",
        "aoi_area_km2": res["aoi_area_km2"],
        "utm_epsg": res["utm_epsg"],
        "building_count": res["building_count"],
        "building_density_per_km2": res["building_density_per_km2"],
        "vector_built_coverage_pct": res["vector_built_coverage_pct"],
        "satellite_ndbi_built_proxy_pct": res["satellite_ndbi_built_proxy_pct"],
        "source_contributions": res["source_contributions"],
        "source": source_label,
        "data_timestamp": data_timestamp or datetime.now(timezone.utc).isoformat(),
        "features": res["features"],
    }


def find_nearby_amenities(
    aoi_wgs84: BaseGeometry,
    amenities: list[dict[str, Any]],
    radius_m: float = 2000.0,
    source_label: str = "OpenStreetMap",
    data_timestamp: str | None = None,
    vector_available: bool = True,
) -> dict[str, Any]:
    """5. Count and measure metric distances to schools, hospitals, pharmacies, shops, and transit."""
    search_zone = create_buffer(aoi_wgs84.centroid, radius_m) if aoi_wgs84.geom_type == "Point" else create_buffer(aoi_wgs84, radius_m)
    center_utm, epsg = project_to_utm(aoi_wgs84.centroid)
    to_utm = Transformer.from_crs(CRS.from_epsg(4326), CRS.from_epsg(epsg), always_xy=True)

    buckets: dict[str, list[dict[str, Any]]] = {
        "school": [],
        "hospital": [],
        "pharmacy": [],
        "shop": [],
        "transit": [],
    }
    matched_features: list[dict[str, Any]] = []

    for feat in amenities:
        try:
            pt = shape(feat["geometry"])
        except Exception:
            continue
        if not search_zone.contains(pt):
            continue
        cat = str(feat.get("properties", {}).get("category", "shop")).lower()
        if cat not in buckets:
            cat = "shop"
        pt_utm = transform(to_utm.transform, pt)
        dist_m = round(float(center_utm.distance(pt_utm)), 1)
        item = {
            "name": feat.get("properties", {}).get("name", cat.title()),
            "category": cat,
            "distance_m": dist_m,
        }
        buckets[cat].append(item)
        feat_copy = {
            "type": "Feature",
            "properties": {**feat.get("properties", {}), "distance_m": dist_m},
            "geometry": feat["geometry"],
        }
        matched_features.append(feat_copy)

    for k in buckets:
        buckets[k].sort(key=lambda x: x["distance_m"])

    return {
        "analysis": "nearby_facilities",
        "radius_m": round(radius_m, 1),
        "data_available": vector_available,
        "schools": {"count": len(buckets["school"]), "nearest_m": buckets["school"][0]["distance_m"] if buckets["school"] else None, "items": buckets["school"][:8]},
        "hospitals": {"count": len(buckets["hospital"]), "nearest_m": buckets["hospital"][0]["distance_m"] if buckets["hospital"] else None, "items": buckets["hospital"][:8]},
        "pharmacies": {"count": len(buckets["pharmacy"]), "nearest_m": buckets["pharmacy"][0]["distance_m"] if buckets["pharmacy"] else None, "items": buckets["pharmacy"][:8]},
        "shops": {"count": len(buckets["shop"]), "nearest_m": buckets["shop"][0]["distance_m"] if buckets["shop"] else None, "items": buckets["shop"][:8]},
        "transit": {"count": len(buckets["transit"]), "nearest_m": buckets["transit"][0]["distance_m"] if buckets["transit"] else None, "items": buckets["transit"][:8]},
        "source": source_label,
        "data_timestamp": data_timestamp or datetime.now(timezone.utc).isoformat(),
        "features": matched_features,
    }


def calculate_nearest_waterbody(
    aoi_wgs84: BaseGeometry,
    waterbodies: list[dict[str, Any]],
    max_search_m: float = 3000.0,
) -> dict[str, Any]:
    """6. Find nearest waterbody in metric UTM coordinates and list waterbodies within search radius."""
    aoi_utm, epsg = project_to_utm(aoi_wgs84)
    to_utm = Transformer.from_crs(CRS.from_epsg(4326), CRS.from_epsg(epsg), always_xy=True)

    candidates: list[dict[str, Any]] = []
    within_features: list[dict[str, Any]] = []
    for feat in waterbodies:
        try:
            g = shape(feat["geometry"])
        except Exception:
            continue
        g_utm = transform(to_utm.transform, g)
        dist_m = round(float(aoi_utm.distance(g_utm)), 1)
        if dist_m <= max_search_m:
            candidates.append(
                {
                    "name": feat.get("properties", {}).get("name", "Unnamed waterbody"),
                    "water_type": feat.get("properties", {}).get("water_type", "water"),
                    "distance_m": dist_m,
                    "intersects_aoi": bool(aoi_utm.intersects(g_utm)),
                }
            )
            within_features.append(
                {
                    "type": "Feature",
                    "properties": {**feat.get("properties", {}), "distance_m": dist_m},
                    "geometry": feat["geometry"],
                }
            )

    candidates.sort(key=lambda x: x["distance_m"])
    nearest = candidates[0] if candidates else None
    return {
        "analysis": "nearest_waterbody",
        "search_radius_m": max_search_m,
        "waterbodies_found_count": len(candidates),
        "nearest_waterbody": nearest,
        "min_distance_m": nearest["distance_m"] if nearest else None,
        "intersects_mapped_waterbody": any(c["intersects_aoi"] for c in candidates),
        "items": candidates[:10],
        "features": within_features,
    }


def calculate_road_accessibility(
    aoi_wgs84: BaseGeometry,
    roads: list[dict[str, Any]],
) -> dict[str, Any]:
    """7. Compute road network length, road density (km/km²), and nearest major road distance."""
    aoi_utm, epsg = project_to_utm(aoi_wgs84)
    to_utm = Transformer.from_crs(CRS.from_epsg(4326), CRS.from_epsg(epsg), always_xy=True)
    aoi_area_km2 = max(aoi_utm.area / 1_000_000.0, 1e-6)
    center_utm = aoi_utm.centroid

    total_len_m = 0.0
    major_distances: list[float] = []
    all_distances: list[float] = []
    road_features: list[dict[str, Any]] = []

    for feat in roads:
        try:
            line = shape(feat["geometry"])
        except Exception:
            continue
        line_utm = transform(to_utm.transform, line)
        dist_m = float(center_utm.distance(line_utm))
        all_distances.append(dist_m)
        hw = str(feat.get("properties", {}).get("highway", "")).lower()
        if hw in {"motorway", "trunk", "primary", "secondary"}:
            major_distances.append(dist_m)
        clipped = line_utm.intersection(aoi_utm)
        if not clipped.is_empty:
            total_len_m += float(clipped.length)
        road_features.append(feat)

    total_len_km = round(total_len_m / 1000.0, 3)
    density_km_per_km2 = round(total_len_km / aoi_area_km2, 2)
    nearest_road_m = round(min(all_distances), 1) if all_distances else None
    nearest_major_m = round(min(major_distances), 1) if major_distances else None

    if nearest_major_m is not None and nearest_major_m <= 350 and density_km_per_km2 >= 4.0:
        tier = "High"
    elif nearest_road_m is not None and nearest_road_m <= 500:
        tier = "Moderate"
    else:
        tier = "Limited / Sparse Vector Coverage"

    return {
        "analysis": "road_accessibility",
        "road_segments_count": len(roads),
        "total_road_length_km": total_len_km,
        "road_density_km_per_km2": density_km_per_km2,
        "nearest_road_m": nearest_road_m,
        "nearest_major_road_m": nearest_major_m,
        "accessibility_tier": tier,
        "features": road_features,
    }


def calculate_landcover_statistics(raster_res: RasterProviderResult) -> dict[str, Any]:
    """8. Run GeoAI Model 1 & Model 3 to summarize land cover and current water extent."""
    if not raster_res.available:
        return {"available": False, "error": raster_res.error or "Satellite raster unavailable."}
    b = raster_res.bands
    lc = infer_landcover(b["ndvi_end"], b["water_prob_end"], b["ndbi_end"], b.get("sar_vv_db"))
    wb = infer_waterbodies(
        b["water_prob_end"],
        b["lon_grid"],
        b["lat_grid"],
        sar_vv_db=b.get("sar_vv_db"),
        observation_period=raster_res.provenance.observation_period,
    )
    return {
        "available": True,
        "model_name": lc["model_name"],
        "class_percentages": lc["class_percentages"],
        "dominant_class": lc["dominant_class"],
        "mean_confidence": lc["mean_confidence"],
        "water_coverage_pct": wb["water_coverage_pct"],
        "water_area_ha": wb["water_area_ha"],
        "water_polygons": wb["water_polygons"],
    }


def calculate_historical_landcover_change(
    raster_res: RasterProviderResult, start_year: int = 2018, end_year: int = 2025
) -> dict[str, Any]:
    """9. Run GeoAI Model 4 to quantify multi-year land-cover conversions."""
    if not raster_res.available:
        return {"available": False, "error": raster_res.error or "Historical satellite raster unavailable."}
    b = raster_res.bands
    res = infer_temporal_change(
        ndvi_start=b["ndvi_start"],
        water_start=b["water_prob_start"],
        ndbi_start=b["ndbi_start"],
        ndvi_end=b["ndvi_end"],
        water_end=b["water_prob_end"],
        ndbi_end=b["ndbi_end"],
        lon_grid=b["lon_grid"],
        lat_grid=b["lat_grid"],
        start_year=start_year,
        end_year=end_year,
    )
    res["available"] = True
    return res


def calculate_elevation_statistics(raster_res: RasterProviderResult) -> dict[str, Any]:
    """10. Compute elevation statistics from Copernicus DEM / terrain grid."""
    if not raster_res.available or "elevation_m" not in raster_res.bands:
        return {"available": False, "error": raster_res.error or "DEM elevation layer unavailable."}
    elev = raster_res.bands["elevation_m"]
    return {
        "available": True,
        "min_m": round(float(np.min(elev)), 2),
        "mean_m": round(float(np.mean(elev)), 2),
        "median_m": round(float(np.median(elev)), 2),
        "max_m": round(float(np.max(elev)), 2),
        "relief_range_m": round(float(np.max(elev) - np.min(elev)), 2),
    }


def calculate_slope(raster_res: RasterProviderResult) -> dict[str, Any]:
    """11. Compute terrain slope in degrees using metric pixel spacing."""
    if not raster_res.available or "elevation_m" not in raster_res.bands:
        return {"available": False, "error": raster_res.error or "DEM unavailable for slope."}
    elev = raster_res.bands["elevation_m"]
    lon_grid = raster_res.bands["lon_grid"]
    lat_grid = raster_res.bands["lat_grid"]

    mean_lat_rad = np.radians(float(np.mean(lat_grid)))
    dlon_deg = abs(float(lon_grid[0, 1] - lon_grid[0, 0])) if elev.shape[1] > 1 else 0.0003
    dlat_deg = abs(float(lat_grid[0, 0] - lat_grid[1, 0])) if elev.shape[0] > 1 else 0.0003

    dx_m = max(dlon_deg * 111320.0 * np.cos(mean_lat_rad), 1.0)
    dy_m = max(dlat_deg * 110540.0, 1.0)
    dz_dy, dz_dx = np.gradient(elev, dy_m, dx_m)
    slope_deg = np.degrees(np.arctan(np.sqrt(dz_dx ** 2 + dz_dy ** 2)))

    return {
        "available": True,
        "mean_slope_deg": round(float(np.mean(slope_deg)), 2),
        "max_slope_deg": round(float(np.max(slope_deg)), 2),
        "flat_terrain_pct": round(float(np.mean(slope_deg < 2.0) * 100.0), 2),
        "slope_grid": slope_deg,
    }


def calculate_flood_exposure(
    raster_res: RasterProviderResult,
    nearest_waterbody_m: float | None = None,
) -> dict[str, Any]:
    """12. Run GeoAI Model 5 combining terrain, slope, SAR, and waterbody proximity."""
    if not raster_res.available:
        return {"available": False, "error": raster_res.error or "Satellite/DEM layers unavailable."}
    slope_res = calculate_slope(raster_res)
    if not slope_res["available"]:
        return {"available": False, "error": slope_res["error"]}

    b = raster_res.bands
    res = infer_flood_exposure(
        elevation_m=b["elevation_m"],
        slope_deg=slope_res["slope_grid"],
        water_prob_historical=b["water_prob_start"],
        water_prob_recent=b["water_prob_end"],
        lon_grid=b["lon_grid"],
        lat_grid=b["lat_grid"],
        nearest_waterbody_m=nearest_waterbody_m,
        sar_vv_db=b.get("sar_vv_db"),
    )
    res["available"] = True
    return res


def calculate_landslide_susceptibility(
    polygon_wgs84: BaseGeometry,
    raster_res: RasterProviderResult,
    roads: list[dict[str, Any]] | None = None,
    buildings: list[dict[str, Any]] | None = None,
    amenities: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run Model 6 (Vagamon 2018 RF) on a 30m UTM DEM stack + OSM roads for landslide susceptibility & impact."""
    if not raster_res.available or "elevation_m" not in raster_res.bands:
        return {"available": False, "error": raster_res.error or "DEM elevation layer unavailable."}
    b = raster_res.bands
    return infer_landslide_susceptibility(
        polygon_wgs84=polygon_wgs84,
        elevation_m=b["elevation_m"],
        roads_geojson=roads,
        buildings_geojson=buildings,
        amenities_geojson=amenities,
        dem_utm_30m=b.get("dem_utm_30m"),
        dem_utm_transform=b.get("dem_utm_transform"),
        dem_utm_epsg=b.get("dem_utm_epsg"),
        dem_utm_res_m=b.get("dem_utm_res_m"),
    )


def compare_selected_regions(
    region_a_name: str,
    region_a_metrics: dict[str, Any],
    region_b_name: str,
    region_b_metrics: dict[str, Any],
) -> dict[str, Any]:
    """13. Compare two selected regions across core spatial and environmental indicators."""
    def _num(d: dict[str, Any], *path: str) -> float | None:
        cur: Any = d
        for key in path:
            if not isinstance(cur, dict) or key not in cur:
                return None
            cur = cur[key]
        return float(cur) if isinstance(cur, (int, float)) else None

    fields = [
        ("Area (km²)", ("area", "area_km2")),
        ("Building Density (/km²)", ("building_density", "building_density_per_km2")),
        ("Mean Elevation (m)", ("elevation", "mean_m")),
        ("Nearest Waterbody (m)", ("waterbody_proximity", "min_distance_m")),
        ("Modelled Flood Susceptibility Index", ("flood_exposure", "mean_susceptibility_index")),
        ("Schools Nearby", ("nearby_amenities", "schools", "count")),
        ("Hospitals Nearby", ("nearby_amenities", "hospitals", "count")),
    ]
    rows = []
    for label, path in fields:
        va = _num(region_a_metrics, *path)
        vb = _num(region_b_metrics, *path)
        delta = round(va - vb, 3) if (va is not None and vb is not None) else None
        rows.append({"metric": label, region_a_name: va, region_b_name: vb, "difference_a_minus_b": delta})

    return {"analysis": "region_comparison", "region_a": region_a_name, "region_b": region_b_name, "comparison_rows": rows}


def _round_coords(coords: Any) -> Any:
    if isinstance(coords, (float, int)):
        return round(float(coords), 5)
    if isinstance(coords, list):
        return [_round_coords(c) for c in coords]
    return coords


def generate_geojson_overlay(
    layer_id: str,
    name: str,
    category: str,
    color: str,
    features: list[dict[str, Any]],
    provenance: DataProvenance,
    visible: bool = True,
) -> MapOverlayLayer:
    """14. Package analytical GeoJSON features with compact 5-decimal coordinates for fast MapLibre loading."""
    compact_features: list[dict[str, Any]] = []
    for f in features:
        geom = f.get("geometry") or {}
        compact_features.append(
            {
                "type": "Feature",
                "properties": f.get("properties") or {},
                "geometry": {
                    "type": geom.get("type", "Polygon"),
                    "coordinates": _round_coords(geom.get("coordinates", [])),
                },
            }
        )
    return MapOverlayLayer(
        id=layer_id,
        name=name,
        category=category,  # type: ignore[arg-type]
        color=color,
        visible=visible,
        geojson={"type": "FeatureCollection", "features": compact_features},
        provenance=provenance,
    )


def _encode_rgba_overlay(
    layer_id: str,
    name: str,
    color: str,
    rgba: np.ndarray,
    bounds_4326: tuple[float, float, float, float],
    provenance: DataProvenance,
    visible: bool,
    resampling: Image.Resampling = Image.Resampling.BILINEAR,
) -> MapOverlayLayer:
    """Encode an RGBA NumPy array into a lightweight WebP MapOverlayLayer (~15-30 KB instead of 500 KB PNG)."""
    img = Image.fromarray(rgba, mode="RGBA").resize((256, 256), resampling)
    buf = io.BytesIO()
    img.save(buf, format="WEBP", quality=82, method=4)
    data_url = "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    minx, miny, maxx, maxy = bounds_4326
    coords = [
        [float(minx), float(maxy)],
        [float(maxx), float(maxy)],
        [float(maxx), float(miny)],
        [float(minx), float(miny)],
    ]
    return MapOverlayLayer(
        id=layer_id,
        name=name,
        category="raster_image",
        color=color,
        visible=visible,
        geojson={"type": "FeatureCollection", "features": []},
        image_data_url=data_url,
        image_bounds=coords,
        provenance=provenance,
    )


def generate_rgb_image_overlay(
    layer_id: str,
    name: str,
    color: str,
    r_band: np.ndarray,
    g_band: np.ndarray,
    b_band: np.ndarray,
    bounds_4326: tuple[float, float, float, float],
    provenance: DataProvenance,
    visible: bool = True,
) -> MapOverlayLayer:
    """Render Sentinel-2 True-Color RGB with 2nd-98th percentile stretch and gamma brighten."""
    rgb = np.stack(
        [np.asarray(r_band, dtype=np.float32), np.asarray(g_band, dtype=np.float32), np.asarray(b_band, dtype=np.float32)],
        axis=-1,
    )
    out = np.zeros_like(rgb, dtype=np.float32)
    for ch in range(3):
        band = rgb[..., ch]
        valid = band[np.isfinite(band) & (band > 0)]
        if valid.size >= 4:
            lo = float(np.percentile(valid, 2))
            hi = float(np.percentile(valid, 98))
            span = max(hi - lo, 1e-4)
            stretched = np.clip((band - lo) / span, 0.0, 1.0)
        else:
            stretched = np.clip(band * 3.5, 0.0, 1.0)
        # Gamma 1.85 lifts dark urban/shadow areas clearly
        out[..., ch] = np.power(stretched, 1.0 / 1.85)

    h, w, _ = out.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[..., :3] = np.clip(out * 255.0, 0, 255).astype(np.uint8)
    rgba[..., 3] = 242
    return _encode_rgba_overlay(layer_id, name, color, rgba, bounds_4326, provenance, visible=visible)


def generate_raster_image_overlay(
    layer_id: str,
    name: str,
    color: str,
    grid_2d: np.ndarray,
    bounds_4326: tuple[float, float, float, float],
    palette: str,
    vmin: float,
    vmax: float,
    provenance: DataProvenance,
    visible: bool = False,
) -> MapOverlayLayer:
    """Render a 2D satellite/terrain raster array into a bright high-contrast RGBA PNG overlay."""
    arr = np.asarray(grid_2d, dtype=np.float32)
    span = max(vmax - vmin, 1e-6)
    norm = np.clip((arr - vmin) / span, 0.0, 1.0)
    h, w = norm.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)

    if palette == "ndvi":
        # Bright Crimson/Amber (urban/barren) -> Luminous Yellow -> Vibrant Emerald Green
        low_t = np.clip(norm * 2.0, 0.0, 1.0)
        hi_t = np.clip((norm - 0.5) * 2.0, 0.0, 1.0)
        r = np.where(norm < 0.5, 239 + (250 - 239) * low_t, 250 + (34 - 250) * hi_t)
        g = np.where(norm < 0.5, 68 + (204 - 68) * low_t, 204 + (197 - 204) * hi_t)
        b = np.where(norm < 0.5, 68 + (21 - 68) * low_t, 21 + (94 - 21) * hi_t)
        rgba[..., 0] = np.clip(r, 0, 255).astype(np.uint8)
        rgba[..., 1] = np.clip(g, 0, 255).astype(np.uint8)
        rgba[..., 2] = np.clip(b, 0, 255).astype(np.uint8)
        rgba[..., 3] = 195
    elif palette == "water":
        # Ch. 19 Water Segmentation style: transparent dry land -> glowing Cyan/Blue water mask
        rgba[..., 0] = np.clip(0 * (1.0 - norm) + 37 * norm, 0, 255).astype(np.uint8)
        rgba[..., 1] = np.clip(229 * (1.0 - norm) + 99 * norm, 0, 255).astype(np.uint8)
        rgba[..., 2] = np.clip(255 * (1.0 - norm) + 235 * norm, 0, 255).astype(np.uint8)
        rgba[..., 3] = np.where(norm > 0.30, np.clip(165 + 75 * norm, 0, 240), 0).astype(np.uint8)
    elif palette == "elevation":
        # Bright Sky Cyan -> Emerald -> Sunny Yellow -> Coral Orange
        rgba[..., 0] = np.clip(34 + 215 * norm, 0, 255).astype(np.uint8)
        rgba[..., 1] = np.clip(211 - 95 * np.abs(norm - 0.55) * 2.0, 0, 255).astype(np.uint8)
        rgba[..., 2] = np.clip(238 * (1.0 - norm) + 36, 0, 255).astype(np.uint8)
        rgba[..., 3] = 185
    elif palette == "landslide":
        # Inverted RdYlGn matching QGIS style: Calm Green (0.0 Low) -> Amber Yellow (0.5) -> Vivid Red (1.0 High)
        low_t = np.clip(norm * 2.0, 0.0, 1.0)
        hi_t = np.clip((norm - 0.5) * 2.0, 0.0, 1.0)
        r = np.where(norm < 0.5, 34 + (250 - 34) * low_t, 250 + (220 - 250) * hi_t)
        g = np.where(norm < 0.5, 197 + (204 - 197) * low_t, 204 + (38 - 204) * hi_t)
        b = np.where(norm < 0.5, 94 + (21 - 94) * low_t, 21 + (38 - 21) * hi_t)
        rgba[..., 0] = np.clip(r, 0, 255).astype(np.uint8)
        rgba[..., 1] = np.clip(g, 0, 255).astype(np.uint8)
        rgba[..., 2] = np.clip(b, 0, 255).astype(np.uint8)
        rgba[..., 3] = np.where(norm < 0.20, 115, 195).astype(np.uint8)
    else:  # "sar" / hazard backscatter
        rgba[..., 0] = np.clip(56 + 195 * norm, 0, 255).astype(np.uint8)
        rgba[..., 1] = np.clip(189 - 110 * norm + 50, 0, 255).astype(np.uint8)
        rgba[..., 2] = np.clip(248 * (1.0 - norm) + 60, 0, 255).astype(np.uint8)
        rgba[..., 3] = 190

    return _encode_rgba_overlay(layer_id, name, color, rgba, bounds_4326, provenance, visible=visible)
