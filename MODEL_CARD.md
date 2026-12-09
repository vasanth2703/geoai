# MODEL_CARD.md — GeoAI Model Library Documentation

All models are registered in `backend/app/geoai/registry.py` with explicit versions, input/output schemas, and validation disclosures.

## 1. `landcover_rf_baseline` (v0.1.0)
- **Task:** Pixel-level Land-Cover Classification (`water`, `vegetation`, `built_up`, `bare_land`).
- **Inputs:** Sentinel-2 `NDVI`, `water_prob` (MNDWI-derived), `NDBI`, optional Sentinel-1 `VV (dB)`.
- **Architecture:** `scikit-learn` Random Forest (`n_estimators=40`, `max_depth=6`) fitted on deterministic physical spectral/SAR class prototypes.
- **Validation & Limitations:** **Not trained on field-surveyed Chennai ground-truth polygons**; serves as a transparent baseline classifier. Seasonal fallow land or turbid marsh water can overlap spectrally with bare soil.

## 2. `building_fusion_dedup` (v0.2.0)
- **Task:** Multi-source Building Footprint Integration & Spatial Deduplication.
- **Inputs:** AOI geometry (projected to local UTM via `pyproj`), OSM buildings, Overture buildings (`ODbL`), Microsoft Global ML Building Footprints (`CDLA-Permissive-2.0`), optional Sentinel-2 NDBI built-up proxy.
- **Method:** Spatial hash-grid matching using `IoU >= 0.35` and centroid distance `< 0.00004°` (~4.5 m) to prevent double-counting overlapping footprints across all sources.
- **Compliance & Limitations:** Visual basemaps (Esri World Imagery & OSM raster tiles) are strictly excluded from ML ingestion (`compliance.py`). Any future `SAM 2` GeoTIFF detector is gated (`sam2_guardrail.py`) to strictly verified client-owned orthophotos.

## 3. `waterbody_sar_optical` (v0.1.0)
- **Task:** Surface Water-Associated Land-Cover Detection.
- **Inputs:** Optical MNDWI/NDWI water probability + Sentinel-1 SAR `VV (dB)`.
- **Method:** Weighted fusion (`0.65 * optical + 0.35 * sar_water_prob`, falling back to optical if SAR is absent), vectorized into GeoJSON polygons with geodesic area in hectares.
- **Limitations:** Single-date snapshots reflect water extent at observation time, not full legal tank boundaries (FTL).

## 4. `temporal_landcover_change` (v0.1.0)
- **Task:** Bi-temporal Land-Cover Transition Detection (e.g., `2018 -> 2025`).
- **Outputs:** Class transition percentages (`potential_water_to_builtup_pct`, `vegetation_to_builtup_pct`, `bare_land_to_builtup_pct`) and vectorized transition polygons.
- **Terminology Policy:** Reports *potential land-cover conversion* of *historical water-associated land cover*; does **not** assert legal encroachment without cadastral/FMB verification.

## 5. `flood_sar_dem_susceptibility` (v0.1.0)
- **Task:** Observed Historical Inundation vs. Modelled Flood Susceptibility.
- **Method:**
  1. Observed indicator: historical/recent water mask OR SAR dark pixels (`VV <= -15 dB`) strictly guarded by flat slope (`<= 2.5°`) and lower 45th-percentile elevation to reduce road/shadow false positives.
  2. Modelled susceptibility index (`0..1`): `0.40 * low_relative_elevation + 0.25 * flat_slope + 0.35 * water_persistence * proximity_factor`.
- **Limitations:** Heuristic multi-factor susceptibility index; **not** a calibrated hydrodynamic flood forecast or statutory flood clearance.

## 6. `landslide_rf_susceptibility` (v0.1.0)
- **Task:** Pixel-level Landslide Susceptibility & Infrastructure Exposure (`Low < 0.35`, `Moderate 0.35–0.65`, `High >= 0.65`).
- **Inputs:** Copernicus DEM GLO-30 reprojected with Bilinear resampling to `30 m` local UTM (`EPSG:326xx`), Horn 3x3 `Slope_1` (deg), `northness`/`eastness` ($\cos/\sin$ Aspect), GRASS-aligned `pcurv_1`/`planc_1` curvature, and Euclidean `droad_1` (m) from OSM road vectors.
- **Training Data & Validation:** Trained via `scikit-learn` Random Forest (`n_estimators=300`, `max_depth=10`, `min_samples_leaf=4`, `class_weight="balanced"`) on `353` Vagamon, Kerala samples (`112` mapped 2018 monsoon landslides from ESSD/DANS `doi:10.17026/dans-x6c-y7x2` + `241` buffered non-landslides). **5-fold Spatial Block CV ROC-AUC: `0.8656`**, **PR-AUC: `0.7296`**.
- **Scope & Limitations:** Calibrated on Vagamon / Western Ghats (EPSG:32643) 2018 monsoon failures; cross-region runs compute live local UTM 30m terrain features everywhere on Earth but are explicitly disclosed as **exploratory / uncalibrated** for non-Western Ghats rainfall and lithology. Does not include geotechnical borehole or real-time rainfall gauge data.
