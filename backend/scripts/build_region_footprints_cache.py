"""Pre-cache Overture Maps (ODbL) and Microsoft Global ML Building Footprints (CDLA-Permissive-2.0)
locally and into Neon Lakebase Postgres/PostGIS for the 5 curated target Indian regions.

Usage:
    python scripts/build_region_footprints_cache.py --region all
    python scripts/build_region_footprints_cache.py --region vagamon_kerala --skip-neon
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config import settings
from app.db.store import store
from app.providers.footprints_fetcher import fetch_ms_buildings_bbox, fetch_overture_bbox
from app.spatial.regions import TARGET_INDIAN_REGIONS, get_region_by_id


def cache_region(region: dict, push_to_neon: bool = True) -> dict:
    region_id = region["id"]
    bbox = tuple(region["bbox_wgs84"])
    out_dir = Path(settings.geoai_cache_dir) / "regions" / region_id
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n=== Caching region '{region_id}' ({region['name']}) bbox={bbox} ===")

    ov_b, ov_p, ov_obs = fetch_overture_bbox(bbox, include_places=True)
    print(f"  Overture Maps: {len(ov_b)} buildings, {len(ov_p)} places")
    (out_dir / "overture_buildings.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": ov_b}), encoding="utf-8"
    )
    (out_dir / "overture_places.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": ov_p}), encoding="utf-8"
    )

    ms_b, ms_obs = fetch_ms_buildings_bbox(bbox, cache_dir=Path(settings.geoai_cache_dir))
    print(f"  Microsoft Global ML Buildings: {len(ms_b)} buildings ({ms_obs})")
    (out_dir / "ms_buildings.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": ms_b}), encoding="utf-8"
    )

    neon_counts: dict[str, int] = {}
    if push_to_neon:
        neon_counts["overture_buildings"] = store.save_precomputed_footprints(
            region_id, "overture_buildings", ov_b, "Overture Maps Foundation (ODbL)", ov_obs
        )
        neon_counts["overture_places"] = store.save_precomputed_footprints(
            region_id, "overture_places", ov_p, "Overture Maps Foundation (ODbL)", ov_obs
        )
        neon_counts["ms_buildings"] = store.save_precomputed_footprints(
            region_id, "ms_buildings", ms_b, "Microsoft Global ML Building Footprints (CDLA-Permissive-2.0)", ms_obs
        )
        print(f"  Synced to Neon/DB backend ({store.backend_name}): {neon_counts}")

    manifest = {
        "region_id": region_id,
        "name": region["name"],
        "bbox_wgs84": list(bbox),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "licenses": {
            "overture": "ODbL",
            "ms_buildings": "CDLA-Permissive-2.0",
        },
        "counts": {
            "overture_buildings": len(ov_b),
            "overture_places": len(ov_p),
            "ms_buildings": len(ms_b),
        },
        "neon_synced": push_to_neon and store.backend_name.startswith("neon"),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Pre-cache Overture & Microsoft ML building footprints for target regions.")
    parser.add_argument("--region", default="all", help="Region ID or 'all'")
    parser.add_argument("--skip-neon", action="store_true", help="Write local disk cache only")
    args = parser.parse_args()

    targets = TARGET_INDIAN_REGIONS if args.region == "all" else [get_region_by_id(args.region)]
    targets = [t for t in targets if t is not None]
    if not targets:
        raise SystemExit(f"Unknown region '{args.region}'.")

    manifests = []
    for reg in targets:
        manifests.append(cache_region(reg, push_to_neon=not args.skip_neon))

    print("\nCompleted regional footprint caching:")
    print(json.dumps(manifests, indent=2))


if __name__ == "__main__":
    main()
