"""Model 1: Pixel-level Land-Cover Classification (Water, Vegetation, Built-up, Bare land)."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.geoai.registry import GeoAIModelSpec, registry

LANDCOVER_CLASSES = {
    0: "water",
    1: "vegetation",
    2: "built_up",
    3: "bare_land",
}


_BASELINE_RF: Any = None


def _train_baseline_rf() -> Any:
    """Fit a small deterministic spectral-rule baseline RandomForest over physical index prototypes."""
    from sklearn.ensemble import RandomForestClassifier

    rng = np.random.default_rng(42)
    # Features: [ndvi, water_prob, ndbi, sar_vv_db]
    samples_per_class = 80
    x_water = np.column_stack([
        rng.normal(-0.15, 0.08, samples_per_class),
        rng.normal(0.82, 0.10, samples_per_class),
        rng.normal(-0.25, 0.10, samples_per_class),
        rng.normal(-17.5, 1.8, samples_per_class),
    ])
    x_veg = np.column_stack([
        rng.normal(0.58, 0.10, samples_per_class),
        rng.normal(0.10, 0.06, samples_per_class),
        rng.normal(-0.22, 0.08, samples_per_class),
        rng.normal(-10.5, 1.5, samples_per_class),
    ])
    x_built = np.column_stack([
        rng.normal(0.08, 0.07, samples_per_class),
        rng.normal(0.08, 0.05, samples_per_class),
        rng.normal(0.28, 0.09, samples_per_class),
        rng.normal(-7.5, 1.8, samples_per_class),
    ])
    x_bare = np.column_stack([
        rng.normal(0.14, 0.07, samples_per_class),
        rng.normal(0.12, 0.06, samples_per_class),
        rng.normal(0.03, 0.07, samples_per_class),
        rng.normal(-11.5, 1.6, samples_per_class),
    ])

    X = np.vstack([x_water, x_veg, x_built, x_bare])
    y = np.repeat([0, 1, 2, 3], samples_per_class)
    clf = RandomForestClassifier(n_estimators=40, max_depth=6, random_state=42)
    clf.fit(X, y)
    return clf


_BASELINE_RF = None


def _get_baseline_rf() -> Any:
    global _BASELINE_RF
    if _BASELINE_RF is None:
        _BASELINE_RF = _train_baseline_rf()
    return _BASELINE_RF


def infer_landcover(
    ndvi: np.ndarray,
    water_prob: np.ndarray,
    ndbi: np.ndarray,
    sar_vv_db: np.ndarray | None = None,
) -> dict[str, Any]:
    """Classify pixels into Water, Vegetation, Built-up, and Bare land with probabilities."""
    shape_2d = ndvi.shape
    sar_arr = sar_vv_db if sar_vv_db is not None else np.full(shape_2d, -10.5, dtype=np.float32)

    features = np.column_stack([
        ndvi.ravel(),
        water_prob.ravel(),
        ndbi.ravel(),
        sar_arr.ravel(),
    ])
    probs = _get_baseline_rf().predict_proba(features)
    preds = np.argmax(probs, axis=1).reshape(shape_2d)
    confidences = np.max(probs, axis=1).reshape(shape_2d)

    total = float(preds.size) if preds.size > 0 else 1.0
    class_pct = {
        label: round(float(np.sum(preds == cid)) / total * 100.0, 2)
        for cid, label in LANDCOVER_CLASSES.items()
    }
    return {
        "model_name": "landcover_rf_baseline",
        "version": "0.1.0",
        "class_map": preds,
        "confidence_map": confidences,
        "mean_confidence": round(float(np.mean(confidences)), 3),
        "class_percentages": class_pct,
        "dominant_class": max(class_pct.items(), key=lambda kv: kv[1])[0],
    }


registry.register(
    GeoAIModelSpec(
        name="landcover_rf_baseline",
        version="0.1.0",
        description="Random Forest pixel-level land-cover classifier over Sentinel spectral/SAR features (Water, Vegetation, Built-up, Bare land).",
        input_requirements=["ndvi", "water_prob", "ndbi", "optional sar_vv_db"],
        output_schema={"class_percentages": "dict[str, float]", "mean_confidence": "float", "dominant_class": "str"},
        validation_info="Baseline classifier fitted on physical spectral/SAR prototypes; not yet field-calibrated on labeled Chennai ground truth.",
        inference_fn=infer_landcover,
        metadata={"classes": list(LANDCOVER_CLASSES.values()), "architecture": "RandomForestClassifier (40 trees)"},
    )
)
