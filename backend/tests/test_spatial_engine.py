"""Tests for the 14 reusable spatial analysis functions and GeoAI models."""

import numpy as np
from shapely.geometry import Polygon

from app.geoai.buildings import deduplicate_building_footprints
from app.providers.demo_chennai import DemoChennaiSatelliteProvider, DemoChennaiVectorProvider
from app.spatial.engine import (
    calculate_building_density,
    calculate_elevation_statistics,
    calculate_flood_exposure,
    calculate_geometry_area,
    calculate_historical_landcover_change,
    calculate_landcover_statistics,
    calculate_nearest_waterbody,
    calculate_road_accessibility,
    calculate_slope,
    compare_selected_regions,
    count_buildings,
    create_buffer,
    find_nearby_amenities,
    calculate_landslide_susceptibility,
    generate_geojson_overlay,
    generate_raster_image_overlay,
    generate_rgb_image_overlay,
)

MEDAVAKKAM_POLY = Polygon([
    (80.188, 12.912),
    (80.214, 12.912),
    (80.214, 12.934),
    (80.188, 12.934),
    (80.188, 12.912),
])


def test_area_and_metric_buffer():
    area_res = calculate_geometry_area(MEDAVAKKAM_POLY)
    assert area_res["utm_epsg"] == 32644
    assert 6.0 <= area_res["area_km2"] <= 8.0

    buf = create_buffer(MEDAVAKKAM_POLY.centroid, 1000.0)
    buf_area = calculate_geometry_area(buf)
    # Circle of radius 1000m has area pi * 1^2 ~= 3.14 km2
    assert 3.05 <= buf_area["area_km2"] <= 3.22


def test_building_deduplication_prevents_double_counting():
    b1 = {"type": "Feature", "properties": {"id": "osm_1"}, "geometry": {"type": "Polygon", "coordinates": [[[80.19, 12.92], [80.1902, 12.92], [80.1902, 12.9202], [80.19, 12.9202], [80.19, 12.92]]]}}
    b1_dup = {"type": "Feature", "properties": {"id": "ov_1"}, "geometry": {"type": "Polygon", "coordinates": [[[80.19, 12.92], [80.1902, 12.92], [80.1902, 12.9202], [80.19, 12.9202], [80.19, 12.92]]]}}
    b2 = {"type": "Feature", "properties": {"id": "ov_2"}, "geometry": {"type": "Polygon", "coordinates": [[[80.195, 12.925], [80.1952, 12.925], [80.1952, 12.9252], [80.195, 12.9252], [80.195, 12.925]]]}}

    res = deduplicate_building_footprints([b1], [b1_dup, b2])
    assert res["building_count"] == 2
    assert res["source_contributions"]["osm_unique"] == 1
    assert res["source_contributions"]["overture_unique"] == 1

    # 3-way deduplication with Microsoft Global ML Building Footprints
    ms_dup_of_b2 = {"type": "Feature", "properties": {"id": "ms_dup"}, "geometry": b2["geometry"]}
    ms_new = {"type": "Feature", "properties": {"id": "ms_3"}, "geometry": {"type": "Polygon", "coordinates": [[[80.199, 12.929], [80.1992, 12.929], [80.1992, 12.9292], [80.199, 12.9292], [80.199, 12.929]]]}}
    res3 = deduplicate_building_footprints([b1], [b1_dup, b2], ms_buildings=[ms_dup_of_b2, ms_new])
    assert res3["building_count"] == 3
    assert res3["source_contributions"]["ms_buildings_unique"] == 1


def test_full_spatial_engine_pipeline_with_demo_data():
    vec = DemoChennaiVectorProvider().fetch_region_vectors(MEDAVAKKAM_POLY)
    sat = DemoChennaiSatelliteProvider().fetch_demo_rasters(MEDAVAKKAM_POLY, 2018, 2025)

    cnt = count_buildings(MEDAVAKKAM_POLY, vec.buildings)
    assert cnt["count"] > 0

    dens = calculate_building_density(MEDAVAKKAM_POLY, vec.buildings)
    assert dens["building_density_per_km2"] > 0

    fac = find_nearby_amenities(MEDAVAKKAM_POLY, vec.amenities, radius_m=2000)
    assert fac["schools"]["count"] >= 1
    assert fac["hospitals"]["count"] >= 1

    wb = calculate_nearest_waterbody(MEDAVAKKAM_POLY, vec.waterbodies)
    assert wb["waterbodies_found_count"] >= 1

    road = calculate_road_accessibility(MEDAVAKKAM_POLY, vec.roads)
    assert road["road_segments_count"] >= 1

    lc = calculate_landcover_statistics(sat)
    assert lc["available"] is True
    assert abs(sum(lc["class_percentages"].values()) - 100.0) < 0.5

    chg = calculate_historical_landcover_change(sat, 2018, 2025)
    assert chg["available"] is True
    assert "potential_water_to_builtup_pct" in chg["transitions_pct"]

    elev = calculate_elevation_statistics(sat)
    assert elev["min_m"] < elev["max_m"]

    slope = calculate_slope(sat)
    assert slope["mean_slope_deg"] >= 0.0

    flood = calculate_flood_exposure(sat, nearest_waterbody_m=wb["min_distance_m"])
    assert flood["susceptibility_band"] in {"Low", "Moderate", "High"}

    cmp = compare_selected_regions("Region A", {"area": {"area_km2": 5.0}}, "Region B", {"area": {"area_km2": 3.0}})
    assert cmp["comparison_rows"][0]["difference_a_minus_b"] == 2.0

    overlay = generate_geojson_overlay("test", "Test Layer", "vector", "#000000", vec.amenities, vec.provenance)
    assert overlay.geojson["type"] == "FeatureCollection"

    # Bright Sentinel-2 RGB 2%-98% stretch & transparent-dry water mask overlay check
    r_band = np.full((16, 16), 0.12, dtype=np.float32)
    r_band[0:4, 0:4] = 0.04
    r_band[8:12, 8:12] = 0.25
    rgb_ov = generate_rgb_image_overlay("rgb", "RGB", "#0ea5e9", r_band, r_band, r_band, MEDAVAKKAM_POLY.bounds, sat.provenance)
    assert rgb_ov.image_data_url is not None and rgb_ov.image_data_url.startswith(("data:image/webp;base64,", "data:image/png;base64,"))

    water_ov = generate_raster_image_overlay("water", "Water", "#0284c7", sat.bands["water_prob_end"], MEDAVAKKAM_POLY.bounds, "water", 0.0, 1.0, sat.provenance)
    assert water_ov.category == "raster_image" and water_ov.image_bounds is not None

    # Model 6: Landslide RF susceptibility (outside Vagamon discloses cross-region transfer cleanly)
    ls = calculate_landslide_susceptibility(MEDAVAKKAM_POLY, sat, roads=vec.roads, buildings=vec.buildings, amenities=vec.amenities)
    assert ls["available"] is True
    assert ls["model_name"] == "landslide_rf_susceptibility"
    assert ls["within_vagamon_training_domain"] is False
    assert "uncalibrated" in ls["transferability_note"].lower()

    # Verify version-independent JSON forest matches sklearn pkl predictions closely
    from app.geoai.landslide import _get_landslide_forest, _get_landslide_rf, _predict_forest_json
    forest = _get_landslide_forest()
    rf = _get_landslide_rf()
    assert forest is not None and rf is not None
    x_sample = np.array([[900.0, 22.0, 0.2, -0.5, 0.01, -0.01, 120.0]], dtype=np.float32)
    assert abs(float(_predict_forest_json(x_sample, forest)[0]) - float(rf.predict_proba(x_sample)[0, 1])) < 1e-5
    ls_ov = generate_raster_image_overlay("raster_landslide", "Landslide", "#dc2626", ls["susc_grid_4326"], MEDAVAKKAM_POLY.bounds, "landslide", 0.0, 1.0, sat.provenance)
    assert ls_ov.image_data_url is not None and ls_ov.image_data_url.startswith(("data:image/webp;base64,", "data:image/png;base64,"))
