"""Compliant open-license building & place fetchers (Overture Maps ODbL + Microsoft Global ML CDLA-Permissive-2.0)."""

from __future__ import annotations

import csv
import gzip
import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from shapely.geometry import box, mapping, shape

from app.config import settings
from app.geoai.compliance import assert_not_restricted_basemap_source

MS_BUILDINGS_LINKS_URL = "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv"


def _latlon_to_tile(lat: float, lon: float, zoom: int = 9) -> tuple[int, int]:
    lat_r = math.radians(max(-85.05112878, min(85.05112878, lat)))
    n = 2**zoom
    tx = max(0, min(n - 1, int((lon + 180.0) / 360.0 * n)))
    ty = max(0, min(n - 1, int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)))
    return tx, ty


def _tile_to_quadkey(tx: int, ty: int, zoom: int = 9) -> str:
    qk = []
    for i in range(zoom, 0, -1):
        d = 0
        mask = 1 << (i - 1)
        if tx & mask:
            d += 1
        if ty & mask:
            d += 2
        qk.append(str(d))
    return "".join(qk)


def bbox_to_quadkeys(bbox: tuple[float, float, float, float], zoom: int = 9) -> list[str]:
    """Return all Bing zoom-9 QuadKeys covering (minx, miny, maxx, maxy)."""
    minx, miny, maxx, maxy = bbox
    tx1, ty1 = _latlon_to_tile(maxy, minx, zoom)
    tx2, ty2 = _latlon_to_tile(miny, maxx, zoom)
    qks: list[str] = []
    for tx in range(min(tx1, tx2), max(tx1, tx2) + 1):
        for ty in range(min(ty1, ty2), max(ty1, ty2) + 1):
            qks.append(_tile_to_quadkey(tx, ty, zoom))
    return qks


def _load_ms_links_index(cache_dir: Path) -> dict[str, dict[str, str]]:
    """Load/cache Microsoft Global ML Building Footprints India QuadKey manifest."""
    assert_not_restricted_basemap_source(MS_BUILDINGS_LINKS_URL)
    index_file = cache_dir / "ms_buildings_india_index.json"
    if index_file.exists():
        age_s = datetime.now(timezone.utc).timestamp() - index_file.stat().st_mtime
        if age_s < 7 * 86400:
            return json.loads(index_file.read_text(encoding="utf-8"))

    resp = httpx.get(MS_BUILDINGS_LINKS_URL, timeout=30.0)
    resp.raise_for_status()
    india_map: dict[str, dict[str, str]] = {}
    for row in csv.DictReader(io.StringIO(resp.text)):
        if row.get("Location") == "India" and row.get("QuadKey"):
            india_map[row["QuadKey"]] = {
                "url": row["Url"],
                "size": row.get("Size", ""),
                "upload_date": row.get("UploadDate", ""),
            }
    index_file.parent.mkdir(parents=True, exist_ok=True)
    index_file.write_text(json.dumps(india_map), encoding="utf-8")
    return india_map


def fetch_ms_buildings_bbox(
    bbox: tuple[float, float, float, float],
    cache_dir: Path | None = None,
    max_features: int = 25000,
) -> tuple[list[dict[str, Any]], str]:
    """Download/stream and clip Microsoft Global ML Building Footprints (CDLA-Permissive-2.0) for a bbox."""
    root = cache_dir or Path(settings.geoai_cache_dir)
    index = _load_ms_links_index(root)
    qks = bbox_to_quadkeys(bbox, zoom=9)
    minx, miny, maxx, maxy = bbox
    pad = 0.005
    aoi_box = box(*bbox)
    qk_cache_dir = root / "ms_quadkeys"
    qk_cache_dir.mkdir(parents=True, exist_ok=True)

    features: list[dict[str, Any]] = []
    dates: set[str] = set()
    for qk in qks:
        entry = index.get(qk)
        if not entry:
            continue
        url = entry["url"]
        assert_not_restricted_basemap_source(url)
        if entry.get("upload_date"):
            dates.add(entry["upload_date"])

        gz_path = qk_cache_dir / f"{qk}.csv.gz"
        if not gz_path.exists():
            with httpx.stream("GET", url, timeout=120.0) as resp:
                resp.raise_for_status()
                with gz_path.open("wb") as out_f:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                        out_f.write(chunk)

        with gzip.open(gz_path, "rt", encoding="utf-8", errors="ignore") as gz_f:
            for idx, line in enumerate(gz_f):
                if not line:
                    continue
                # Fast first-vertex bbox pre-filter avoids parsing >95% of unrelated city lines
                coords_pos = line.find("[[[")
                if coords_pos != -1:
                    snippet = line[coords_pos + 3 : coords_pos + 64]
                    comma = snippet.find(",")
                    end_br = snippet.find("]", comma + 1) if comma != -1 else -1
                    if comma != -1 and end_br != -1:
                        try:
                            lon0 = float(snippet[:comma])
                            lat0 = float(snippet[comma + 1 : end_br])
                            if not (minx - pad <= lon0 <= maxx + pad and miny - pad <= lat0 <= maxy + pad):
                                continue
                        except ValueError:
                            pass
                try:
                    feat = json.loads(line)
                    geom = shape(feat["geometry"])
                except Exception:
                    continue
                if not aoi_box.intersects(geom):
                    continue
                props = dict(feat.get("properties") or {})
                props["id"] = props.get("id") or f"ms_{qk}_{idx}"
                props["source"] = "Microsoft Global ML Building Footprints"
                props["license"] = "CDLA-Permissive-2.0"
                features.append(
                    {
                        "type": "Feature",
                        "properties": props,
                        "geometry": mapping(geom),
                    }
                )
                if len(features) >= max_features:
                    break
        if len(features) >= max_features:
            break

    obs_period = f"Microsoft Global ML Release ({', '.join(sorted(dates)) or '2026-02'})"
    return features, obs_period


def _extract_primary_name(names_val: Any) -> str:
    if isinstance(names_val, dict):
        return str(names_val.get("primary") or "")
    return str(names_val or "")


def fetch_overture_bbox(
    bbox: tuple[float, float, float, float],
    include_places: bool = True,
    max_features: int = 25000,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    """Query Overture Maps GeoParquet directly over S3 via fast Arrow record batches."""
    import overturemaps.core as ovc
    import shapely

    buildings_out: list[dict[str, Any]] = []
    places_out: list[dict[str, Any]] = []

    reader_b = ovc.record_batch_reader("building", bbox=bbox)
    if reader_b is not None:
        for batch in reader_b:
            col_names = set(batch.schema.names)
            ids = batch.column("id").to_pylist() if "id" in col_names else [""] * batch.num_rows
            names = batch.column("names").to_pylist() if "names" in col_names else [None] * batch.num_rows
            classes = batch.column("class").to_pylist() if "class" in col_names else [""] * batch.num_rows
            heights = batch.column("height").to_pylist() if "height" in col_names else [None] * batch.num_rows
            wkbs = batch.column("geometry").to_pylist()
            geoms = shapely.from_wkb(wkbs)
            for idx in range(batch.num_rows):
                geom = geoms[idx]
                if geom is None or geom.is_empty:
                    continue
                props: dict[str, Any] = {
                    "id": str(ids[idx] or ""),
                    "name": _extract_primary_name(names[idx]),
                    "building_class": str(classes[idx] or ""),
                    "source": "Overture Maps Foundation (Buildings)",
                    "license": "ODbL",
                }
                if heights[idx] is not None:
                    try:
                        props["height"] = float(heights[idx])
                    except Exception:
                        pass
                buildings_out.append({"type": "Feature", "properties": props, "geometry": mapping(geom)})
                if len(buildings_out) >= max_features:
                    break
            if len(buildings_out) >= max_features:
                break

    if include_places:
        try:
            reader_p = ovc.record_batch_reader("place", bbox=bbox)
            if reader_p is not None:
                for batch in reader_p:
                    col_names = set(batch.schema.names)
                    ids = batch.column("id").to_pylist() if "id" in col_names else [""] * batch.num_rows
                    names = batch.column("names").to_pylist() if "names" in col_names else [None] * batch.num_rows
                    cats = batch.column("categories").to_pylist() if "categories" in col_names else [None] * batch.num_rows
                    wkbs = batch.column("geometry").to_pylist()
                    geoms = shapely.from_wkb(wkbs)
                    for idx in range(batch.num_rows):
                        geom = geoms[idx]
                        if geom is None or geom.is_empty:
                            continue
                        cat_val = cats[idx]
                        cat_primary = cat_val.get("primary") if isinstance(cat_val, dict) else str(cat_val or "")
                        places_out.append(
                            {
                                "type": "Feature",
                                "properties": {
                                    "id": str(ids[idx] or ""),
                                    "name": _extract_primary_name(names[idx]),
                                    "category": str(cat_primary or "place"),
                                    "source": "Overture Maps Foundation (Places)",
                                    "license": "ODbL",
                                },
                                "geometry": mapping(geom),
                            }
                        )
                        if len(places_out) >= 3000:
                            break
                    if len(places_out) >= 3000:
                        break
        except Exception:
            places_out = []

    return buildings_out, places_out, "Overture Maps Foundation live Parquet release"
