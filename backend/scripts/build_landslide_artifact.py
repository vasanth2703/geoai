"""Re-fit the Vagamon Random Forest Landslide model in the backend scikit-learn environment."""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold

FEATURE_COLS_RAW = ["elev_1", "Slope_1", "aspect_1", "pcurv_1", "planc_1", "droad_1"]
FEATURE_NAMES = ["elev_1", "Slope_1", "northness", "eastness", "pcurv_1", "planc_1", "droad_1"]


def aspect_to_north_east(aspect_deg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    rad = np.deg2rad(np.where(aspect_deg >= 0, aspect_deg, 0.0))
    north = np.where(aspect_deg >= 0, np.cos(rad), 0.0)
    east = np.where(aspect_deg >= 0, np.sin(rad), 0.0)
    return north.astype(np.float32), east.astype(np.float32)


def main() -> None:
    csv_path = Path(r"c:\Users\LENOVO\GeoAI\qgis_vagamon\vagamon_training_samples.csv")
    out_dir = Path(__file__).resolve().parents[1] / "app" / "geoai" / "artifacts"
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_df = pd.read_csv(csv_path)
    df = raw_df[["X", "Y", "label"] + FEATURE_COLS_RAW].dropna().copy()
    df["northness"], df["eastness"] = aspect_to_north_east(df["aspect_1"].to_numpy())

    X_mat = df[FEATURE_NAMES].to_numpy(dtype=np.float32)
    y = df["label"].to_numpy(dtype=int)

    bx = np.floor((df["X"] - df["X"].min()) / 3500.0).astype(int)
    by = np.floor((df["Y"] - df["Y"].min()) / 3500.0).astype(int)
    blocks = (bx.astype(str) + "_" + by.astype(str)).to_numpy()

    def build_rf() -> RandomForestClassifier:
        return RandomForestClassifier(
            n_estimators=300,
            max_depth=10,
            min_samples_leaf=4,
            class_weight="balanced",
            random_state=42,
            n_jobs=-1,
        )

    sgkf = StratifiedGroupKFold(n_splits=5)
    oof_probs = np.zeros(len(df), dtype=np.float32)
    for tr_idx, va_idx in sgkf.split(X_mat, y, groups=blocks):
        clf = build_rf()
        clf.fit(X_mat[tr_idx], y[tr_idx])
        oof_probs[va_idx] = clf.predict_proba(X_mat[va_idx])[:, 1]

    spatial_auc = float(roc_auc_score(y, oof_probs))
    spatial_ap = float(average_precision_score(y, oof_probs))

    final_rf = build_rf()
    final_rf.fit(X_mat, y)

    joblib.dump(final_rf, out_dir / "landslide_rf.pkl")
    trees = []
    for est in final_rf.estimators_:
        t = est.tree_
        vals = t.value[:, 0, :]
        totals = np.maximum(vals.sum(axis=1), 1e-12)
        trees.append({
            "left": t.children_left.tolist(),
            "right": t.children_right.tolist(),
            "feat": t.feature.tolist(),
            "thresh": [round(float(x), 7) for x in t.threshold.tolist()],
            "prob": [round(float(x), 6) for x in (vals[:, 1] / totals).tolist()],
        })
    (out_dir / "landslide_rf_forest.json").write_text(
        json.dumps({"n_estimators": len(trees), "trees": trees}, separators=(",", ":")),
        encoding="utf-8",
    )
    meta = {
        "model_name": "vagamon_landslide_rf",
        "version": "0.1.0",
        "crs": "EPSG:32643",
        "training_domain_bbox_4326": [76.80, 9.58, 77.00, 9.78],
        "resolution_m": 30.0,
        "feature_order": FEATURE_NAMES,
        "samples_total": int(len(df)),
        "samples_positive": int(y.sum()),
        "samples_negative": int((y == 0).sum()),
        "spatial_block_cv_roc_auc": round(spatial_auc, 4),
        "spatial_block_cv_pr_auc": round(spatial_ap, 4),
        "sklearn_version": sklearn.__version__,
        "feature_importances": {
            name: round(float(val), 4) for name, val in zip(FEATURE_NAMES, final_rf.feature_importances_)
        },
    }
    (out_dir / "landslide_rf_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"Saved native sklearn {sklearn.__version__} artifact -> {out_dir}")
    print(f"Spatial Block 5-Fold CV -> ROC-AUC: {spatial_auc:.4f} | PR-AUC: {spatial_ap:.4f}")


if __name__ == "__main__":
    main()
