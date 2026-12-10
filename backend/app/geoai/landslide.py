"""Model 6: Landslide Susceptibility & Terrain Impact Random Forest (Vagamon 2018 Calibrated)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from rasterio.warp import reproject
from scipy.ndimage import distance_transform_edt
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform

from app.geoai.registry import GeoAIModelSpec, registry
from app.geoai.waterbody import _mask_to_polygons
from app.schemas.analysis import DataProvenance
from app.schemas.geometry import utm_epsg_for_lon_lat

_ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
_FOREST_PATH = _ARTIFACTS_DIR / "landslide_rf_forest.json"
_MODEL_PATH = _ARTIFACTS_DIR / "landslide_rf.pkl"
_META_PATH = _ARTIFACTS_DIR / "landslide_rf_meta.json"

_LANDSLIDE_FOREST: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] | None = None
_LANDSLIDE_RF: Any = None
_LANDSLIDE_META: dict[str, Any] = (
    json.loads(_META_PATH.read_text(encoding="utf-8")) if _META_PATH.exists() else {}
)


def _get_landslide_forest() -> list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] | None:
    """Load version-independent JSON decision forest (immune to scikit-learn/Cython ABI breaks)."""
    global _LANDSLIDE_FOREST
    if _LANDSLIDE_FOREST is None and _FOREST_PATH.exists():
        raw = json.loads(_FOREST_PATH.read_text(encoding="utf-8"))
        _LANDSLIDE_FOREST = [
            (
                np.asarray(t["left"], dtype=np.int32),
                np.asarray(t["right"], dtype=np.int32),
                np.asarray(t["feat"], dtype=np.int16),
                np.asarray(t["thresh"], dtype=np.float32),
                np.asarray(t["prob"], dtype=np.float32),
            )
            for t in raw["trees"]
        ]
    return _LANDSLIDE_FOREST


def _predict_forest_json(X: np.ndarray, forest: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]]) -> np.ndarray:
    """Evaluate Random Forest class-1 probabilities using pure NumPy vector tree traversal."""
    acc = np.zeros(X.shape[0], dtype=np.float64)
    for left, right, feat, thresh, prob in forest:
        node = np.zeros(X.shape[0], dtype=np.int32)
        while True:
            f = feat[node]
            active = f >= 0
            if not np.any(active):
                break
            idx = np.where(active)[0]
            go_left = X[idx, f[idx]] <= thresh[node[idx]]
            node[idx] = np.where(go_left, left[node[idx]], right[node[idx]])
        acc += prob[node]
    return (acc / max(len(forest), 1)).astype(np.float32)


def _get_landslide_rf() -> Any:
    global _LANDSLIDE_RF
    if _LANDSLIDE_RF is None and _MODEL_PATH.exists():
        import joblib

        _LANDSLIDE_RF = joblib.load(_MODEL_PATH)
    return _LANDSLIDE_RF


def aspect_to_north_east(aspect_deg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Convert aspect in degrees clockwise from North into continuous Northness & Eastness."""
    rad = np.deg2rad(np.where(aspect_deg >= 0, aspect_deg, 0.0))
    north = np.where(aspect_deg >= 0, np.cos(rad), 0.0)
    east = np.where(aspect_deg >= 0, np.sin(rad), 0.0)
    return north.astype(np.float32), east.astype(np.float32)


def compute_terrain_derivatives_utm(dem_utm: np.ndarray, pixel_size_m: float) -> dict[str, np.ndarray]:
    """Compute Horn 3x3 slope/aspect and GRASS-aligned profile/plan curvature on a metric grid."""
    pad = np.pad(dem_utm.astype(np.float64), 1, mode="edge")
    z1, z2, z3 = pad[:-2, :-2], pad[:-2, 1:-1], pad[:-2, 2:]
    z4, z5, z6 = pad[1:-1, :-2], pad[1:-1, 1:-1], pad[1:-1, 2:]
    z7, z8, z9 = pad[2:, :-2], pad[2:, 1:-1], pad[2:, 2:]

    dx = max(float(pixel_size_m), 1.0)
    p_grad = ((z3 + 2.0 * z6 + z9) - (z1 + 2.0 * z4 + z7)) / (8.0 * dx)
    q_grad = -(((z7 + 2.0 * z8 + z9) - (z1 + 2.0 * z2 + z3)) / (8.0 * dx))

    slope_deg = np.rad2deg(np.arctan(np.hypot(p_grad, q_grad)))
    aspect_deg = np.where(
        (np.abs(p_grad) + np.abs(q_grad)) > 1e-8,
        (np.rad2deg(np.arctan2(-p_grad, -q_grad)) + 360.0) % 360.0,
        -1.0,
    )

    d2x = (z4 - 2.0 * z5 + z6) / (dx * dx)
    d2y = (z2 - 2.0 * z5 + z8) / (dx * dx)
    d2xy = (-z1 + z3 + z7 - z9) / (4.0 * dx * dx)

    p2 = p_grad**2 + q_grad**2
    p_denom = p2 * np.power(1.0 + p2, 1.5)
    t_denom = p2 * np.sqrt(1.0 + p2)

    pcurv = np.where(
        p_denom > 1e-12,
        -((d2x * p_grad**2 + 2.0 * d2xy * p_grad * q_grad + d2y * q_grad**2) / np.where(p_denom > 1e-12, p_denom, 1.0)),
        0.0,
    )
    planc = np.where(
        t_denom > 1e-12,
        -((d2x * q_grad**2 - 2.0 * d2xy * p_grad * q_grad + d2y * p_grad**2) / np.where(t_denom > 1e-12, t_denom, 1.0)),
        0.0,
    )

    return {
        "slope_deg": slope_deg.astype(np.float32),
        "aspect_deg": aspect_deg.astype(np.float32),
        "pcurv": np.clip(pcurv, -0.5, 0.5).astype(np.float32),
        "planc": np.clip(planc, -0.5, 0.5).astype(np.float32),
    }


def _build_utm_dem_grid(
    polygon_wgs84: BaseGeometry,
    elevation_wgs84: np.ndarray,
    dem_utm_30m: np.ndarray | None = None,
    dem_utm_transform: Any | None = None,
    dem_utm_epsg: int | None = None,
    dem_utm_res_m: float | None = None,
) -> tuple[np.ndarray, Any, int, float]:
    """Return an aligned metric UTM DEM grid (~30m) and affine transform."""
    if dem_utm_30m is not None and dem_utm_transform is not None and dem_utm_epsg is not None:
        return (
            dem_utm_30m.astype(np.float32),
            dem_utm_transform,
            int(dem_utm_epsg),
            float(dem_utm_res_m or 30.0),
        )

    c = polygon_wgs84.centroid
    utm_epsg = utm_epsg_for_lon_lat(c.x, c.y)
    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{utm_epsg}", always_xy=True)
    poly_utm = transform(to_utm.transform, polygon_wgs84)
    ux0, uy0, ux1, uy1 = poly_utm.bounds
    span_x = max(ux1 - ux0, 120.0)
    span_y = max(uy1 - uy0, 120.0)
    res_m = max(30.0, max(span_x, span_y) / 420.0)
    w_utm = max(16, min(420, int(np.ceil(span_x / res_m))))
    h_utm = max(16, min(420, int(np.ceil(span_y / res_m))))
    dst_transform = from_bounds(ux0, uy0, ux1, uy1, w_utm, h_utm)

    minx, miny, maxx, maxy = polygon_wgs84.bounds
    src_h, src_w = elevation_wgs84.shape
    src_transform = from_bounds(minx, miny, maxx, maxy, src_w, src_h)
    dem_utm = np.zeros((h_utm, w_utm), dtype=np.float32)
    reproject(
        source=elevation_wgs84.astype(np.float32),
        destination=dem_utm,
        src_transform=src_transform,
        src_crs="EPSG:4326",
        dst_transform=dst_transform,
        dst_crs=f"EPSG:{utm_epsg}",
        resampling=Resampling.bilinear,
    )
    return dem_utm, dst_transform, utm_epsg, float(res_m)


def infer_landslide_susceptibility(
    polygon_wgs84: BaseGeometry,
    elevation_m: np.ndarray,
    roads_geojson: list[dict[str, Any]] | None = None,
    buildings_geojson: list[dict[str, Any]] | None = None,
    amenities_geojson: list[dict[str, Any]] | None = None,
    dem_utm_30m: np.ndarray | None = None,
    dem_utm_transform: Any | None = None,
    dem_utm_epsg: int | None = None,
    dem_utm_res_m: float | None = None,
) -> dict[str, Any]:
    """Run calibrated Vagamon Random Forest landslide prediction & infrastructure impact assessment."""
    forest = _get_landslide_forest()
    if forest is None and _get_landslide_rf() is None:
        return {"available": False, "error": "Landslide Random Forest model artifact missing."}

    dem_utm, utm_transform, utm_epsg, res_m = _build_utm_dem_grid(
        polygon_wgs84,
        elevation_m,
        dem_utm_30m=dem_utm_30m,
        dem_utm_transform=dem_utm_transform,
        dem_utm_epsg=dem_utm_epsg,
        dem_utm_res_m=dem_utm_res_m,
    )
    h, w = dem_utm.shape
    derivs = compute_terrain_derivatives_utm(dem_utm, res_m)
    north_grid, east_grid = aspect_to_north_east(derivs["aspect_deg"])

    # Compute Euclidean distance to OSM roads in metric UTM pixels
    to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{utm_epsg}", always_xy=True)
    roads_list = roads_geojson or []
    roads_available = len(roads_list) > 0
    if roads_available:
        road_shapes = [transform(to_utm.transform, shape(r["geometry"])) for r in roads_list if r.get("geometry")]
        road_shapes = [g for g in road_shapes if not g.is_empty]
        if road_shapes:
            road_mask = rasterize(
                [(g, 1) for g in road_shapes],
                out_shape=(h, w),
                transform=utm_transform,
                fill=0,
                all_touched=True,
                dtype=np.uint8,
            )
            if np.any(road_mask == 1):
                droad_grid = (distance_transform_edt(road_mask == 0) * res_m).astype(np.float32)
            else:
                droad_grid = np.full((h, w), 160.0, dtype=np.float32)
                roads_available = False
        else:
            droad_grid = np.full((h, w), 160.0, dtype=np.float32)
            roads_available = False
    else:
        droad_grid = np.full((h, w), 160.0, dtype=np.float32)

    # Exact feature order matching landslide_rf_meta.json:
    # ["elev_1", "Slope_1", "northness", "eastness", "pcurv_1", "planc_1", "droad_1"]
    feat_stack = np.stack(
        [
            dem_utm,
            derivs["slope_deg"],
            north_grid,
            east_grid,
            derivs["pcurv"],
            derivs["planc"],
            droad_grid,
        ],
        axis=-1,
    )
    flat = feat_stack.reshape(-1, 7)
    valid_mask = np.all(np.isfinite(flat), axis=1)
    probs = np.zeros(flat.shape[0], dtype=np.float32)
    if np.any(valid_mask):
        if forest is not None:
            probs[valid_mask] = _predict_forest_json(flat[valid_mask], forest)
        else:
            rf_model = _get_landslide_rf()
            if rf_model is not None:
                probs[valid_mask] = rf_model.predict_proba(flat[valid_mask])[:, 1].astype(np.float32)
    susc_utm = probs.reshape(h, w)

    # Mask outside drawn AOI polygon in UTM for accurate area/impact reporting
    poly_utm = transform(to_utm.transform, polygon_wgs84)
    aoi_mask = rasterize(
        [(poly_utm, 1)],
        out_shape=(h, w),
        transform=utm_transform,
        fill=0,
        all_touched=True,
        dtype=np.uint8,
    ) == 1
    aoi_vals = susc_utm[aoi_mask] if np.any(aoi_mask) else susc_utm.ravel()

    low_pct = round(float(np.mean(aoi_vals < 0.35) * 100.0), 2)
    mod_pct = round(float(np.mean((aoi_vals >= 0.35) & (aoi_vals < 0.65)) * 100.0), 2)
    high_pct = round(float(np.mean(aoi_vals >= 0.65) * 100.0), 2)
    mean_susc = round(float(np.mean(aoi_vals)), 3)
    max_susc = round(float(np.max(aoi_vals)), 3)
    risk_band = "High" if (high_pct >= 15.0 or mean_susc >= 0.55) else ("Moderate" if (high_pct >= 4.0 or mean_susc >= 0.35) else "Low")

    # Warp susceptibility probability grid back to WGS84 for MapLibre image overlay & polygon extraction
    minx, miny, maxx, maxy = polygon_wgs84.bounds
    out_dim = min(256, max(h, w))
    wgs_transform = from_bounds(minx, miny, maxx, maxy, out_dim, out_dim)
    susc_4326 = np.full((out_dim, out_dim), -1.0, dtype=np.float32)
    reproject(
        source=susc_utm.astype(np.float32),
        destination=susc_4326,
        src_transform=utm_transform,
        src_crs=f"EPSG:{utm_epsg}",
        dst_transform=wgs_transform,
        dst_crs="EPSG:4326",
        dst_nodata=-1.0,
        resampling=Resampling.bilinear,
    )
    xs = np.linspace(minx, maxx, out_dim)
    ys = np.linspace(maxy, miny, out_dim)
    lon_grid, lat_grid = np.meshgrid(xs, ys)
    susc_4326_clean = np.where(susc_4326 >= 0.0, susc_4326, 0.0)

    high_polys = _mask_to_polygons(susc_4326_clean >= 0.65, lon_grid, lat_grid, max_polys=45)
    for feat in high_polys:
        feat["properties"]["risk_class"] = "High Landslide Susceptibility (p >= 0.65)"

    # Infrastructure & Population Proxy Exposure ("Landslide Impact")
    high_utm_polys = [shape(f["geometry"]) for f in high_polys]
    high_utm_union = transform(to_utm.transform, shape({"type": "GeometryCollection", "geometries": [g.__geo_interface__ for g in high_utm_polys]})) if high_utm_polys else None

    exposed_roads_km = 0.0
    if roads_available and high_utm_union is not None and not high_utm_union.is_empty:
        for r in roads_list:
            if not r.get("geometry"):
                continue
            r_utm = transform(to_utm.transform, shape(r["geometry"]))
            inter = r_utm.intersection(high_utm_union)
            if not inter.is_empty:
                exposed_roads_km += float(inter.length) / 1000.0
    exposed_roads_km = round(exposed_roads_km, 3)

    exposed_buildings = 0
    exposed_buildings_mod = 0
    safe_buildings = 0
    danger_buildings_features: list[dict[str, Any]] = []
    safe_buildings_features: list[dict[str, Any]] = []
    if buildings_geojson:
        for b in buildings_geojson:
            if not b.get("geometry"):
                continue
            b_utm = transform(to_utm.transform, shape(b["geometry"]))
            row, col = rasterio.transform.rowcol(utm_transform, b_utm.centroid.x, b_utm.centroid.y)
            r_clamped = max(0, min(h - 1, int(row)))
            c_clamped = max(0, min(w - 1, int(col)))
            p_val = float(susc_utm[r_clamped, c_clamped])
            if high_utm_union is not None and not high_utm_union.is_empty and b_utm.intersects(high_utm_union):
                p_val = max(p_val, 0.65)
            props = dict(b.get("properties") or {})
            props["susceptibility_score"] = round(p_val, 3)
            if p_val >= 0.65:
                exposed_buildings += 1
                props["risk_zone"] = "High Landslide Danger (p >= 0.65)"
                danger_buildings_features.append({"type": "Feature", "properties": props, "geometry": b["geometry"]})
            elif p_val >= 0.35:
                exposed_buildings_mod += 1
                props["risk_zone"] = "Moderate Landslide Caution (0.35-0.65)"
                danger_buildings_features.append({"type": "Feature", "properties": props, "geometry": b["geometry"]})
            else:
                safe_buildings += 1
                props["risk_zone"] = "Safe / Low-Risk Zone (p < 0.35)"
                safe_buildings_features.append({"type": "Feature", "properties": props, "geometry": b["geometry"]})

    exposed_amenities = 0
    if amenities_geojson and high_utm_union is not None and not high_utm_union.is_empty:
        for a in amenities_geojson:
            if not a.get("geometry"):
                continue
            a_utm = transform(to_utm.transform, shape(a["geometry"]))
            if a_utm.intersects(high_utm_union):
                exposed_amenities += 1

    # Check whether AOI centroid sits inside calibrated Vagamon 2018 training domain
    c = polygon_wgs84.centroid
    dom = _LANDSLIDE_META.get("training_domain_bbox_4326", [76.80, 9.58, 77.00, 9.78])
    within_domain = (dom[0] <= c.x <= dom[2]) and (dom[1] <= c.y <= dom[3])
    transfer_note = (
        f"Within Vagamon 2018 training domain (EPSG:{utm_epsg}, Spatial Block CV ROC-AUC {_LANDSLIDE_META.get('spatial_block_cv_roc_auc', 0.8656)})."
        if within_domain
        else (
            f"Exploratory cross-region inference in EPSG:{utm_epsg}: Random Forest was calibrated on Vagamon "
            "(Western Ghats, Kerala 2018 monsoon inventory) and is uncalibrated for other regions' rainfall & lithology."
        )
    )
    if not roads_available:
        transfer_note += " OSM road vectors were unavailable for this AOI; road proximity held at neutral 160 m."

    slope_aoi = derivs["slope_deg"][aoi_mask] if np.any(aoi_mask) else derivs["slope_deg"].ravel()
    return {
        "available": True,
        "model_name": "landslide_rf_susceptibility",
        "version": _LANDSLIDE_META.get("version", "0.1.0"),
        "utm_epsg": utm_epsg,
        "grid_resolution_m": round(res_m, 1),
        "within_vagamon_training_domain": within_domain,
        "spatial_block_cv_roc_auc": _LANDSLIDE_META.get("spatial_block_cv_roc_auc", 0.8656),
        "mean_susceptibility_index": mean_susc,
        "max_susceptibility_index": max_susc,
        "susceptibility_band": risk_band,
        "low_susceptibility_pct": low_pct,
        "moderate_susceptibility_pct": mod_pct,
        "high_susceptibility_pct": high_pct,
        "mean_slope_deg_30m": round(float(np.mean(slope_aoi)), 2),
        "max_slope_deg_30m": round(float(np.max(slope_aoi)), 2),
        "roads_available": roads_available,
        "exposed_roads_km_high_risk": exposed_roads_km,
        "exposed_buildings_high_risk": exposed_buildings,
        "exposed_buildings_moderate_risk": exposed_buildings_mod,
        "safe_buildings_count": safe_buildings,
        "exposed_amenities_high_risk": exposed_amenities,
        "top_drivers": _LANDSLIDE_META.get("feature_importances", {}),
        "transferability_note": transfer_note,
        "susc_grid_4326": susc_4326_clean,
        "high_susceptibility_polygons": high_polys,
        "danger_buildings_features": danger_buildings_features[:350],
        "safe_buildings_features": safe_buildings_features[:350],
        "limitations": (
            f"{transfer_note} Terrain predictors only (no live rainfall gauge or geotechnical borehole input); "
            "not a statutory geological clearance."
        ),
    }


registry.register(
    GeoAIModelSpec(
        name="landslide_rf_susceptibility",
        version=_LANDSLIDE_META.get("version", "0.1.0"),
        description="Vagamon 2018 inventory-trained Random Forest (30m UTM DEM, Slope, Aspect cos/sin, Profile/Plan Curvature, OSM Road Distance).",
        input_requirements=["cop-dem-glo-30 (30m UTM)", "osm_roads_distance_m"],
        output_schema={
            "mean_susceptibility_index": "float",
            "high_susceptibility_pct": "float",
            "susceptibility_band": "str",
            "exposed_roads_km_high_risk": "float",
        },
        validation_info=f"Spatial Block 5-Fold CV ROC-AUC {_LANDSLIDE_META.get('spatial_block_cv_roc_auc', 0.8656)} on 353 Vagamon samples (112 landslides, 241 non-landslides).",
        inference_fn=infer_landslide_susceptibility,
        metadata=_LANDSLIDE_META,
    )
)
