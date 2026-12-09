"""Live OpenStreetMap Overpass API provider with attribution and local caching."""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.geometry.base import BaseGeometry

from app.config import settings
from app.providers.base import VectorDataProvider, VectorProviderResult
from app.schemas.analysis import DataProvenance

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"

OVERPASS_HEADERS = {
    "User-Agent": "GeoAI-Spatial-Assistant/1.0 (https://github.com/opengeos/geoai)",
    "Accept": "application/json",
}


class OSMOverpassProvider(VectorDataProvider):
    """Fetches real OSM buildings, roads, amenities, and waterbodies via Overpass API with Nominatim fallback."""

    def __init__(self, timeout_s: float = 10.0) -> None:
        self.timeout_s = timeout_s
        self.cache_dir = Path(settings.geoai_cache_dir) / "overpass"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _build_query(
        minx: float,
        miny: float,
        maxx: float,
        maxy: float,
        include_buildings: bool = True,
        include_roads: bool = True,
        include_amenities: bool = True,
        include_water: bool = True,
    ) -> str:
        bbox = f"{miny:.6f},{minx:.6f},{maxy:.6f},{maxx:.6f}"
        # Pad amenity/water lookup ~2 km so nearby hospitals & schools outside the boundary are captured
        pad = 0.018
        wbbox = f"{miny - pad:.6f},{minx - pad:.6f},{maxy + pad:.6f},{maxx + pad:.6f}"
        clauses: list[str] = []
        if include_buildings:
            clauses.append(f'way["building"]({bbox});')
        if include_roads:
            clauses.append(f'way["highway"~"trunk|primary|secondary|tertiary|residential"]({bbox});')
        if include_amenities:
            clauses.append(f'node["amenity"~"school|college|hospital|clinic|doctors|pharmacy|bus_station"]({wbbox});')
            clauses.append(f'way["amenity"~"school|college|hospital|clinic|doctors|pharmacy"]({wbbox});')
        if include_water:
            clauses.append(f'way["natural"="water"]({wbbox});')
            clauses.append(f'way["waterway"]({wbbox});')
        joined = "\n          ".join(clauses)
        out_stmt = "out center geom 5000;" if (include_buildings and not (include_roads or include_amenities or include_water)) else "out center geom;"
        return f"""
        [out:json][timeout:15];
        (
          {joined}
        );
        {out_stmt}
        """

    def _fetch_nominatim_amenities(self, minx: float, miny: float, maxx: float, maxy: float) -> list[dict[str, Any]]:
        """Bounded OpenStreetMap Nominatim fallback when Overpass mirrors time out."""
        pad = 0.018
        viewbox = f"{minx - pad:.6f},{maxy + pad:.6f},{maxx + pad:.6f},{miny - pad:.6f}"
        elements: list[dict[str, Any]] = []
        seen_ids: set[Any] = set()
        for query_term, amenity_tag in [("hospital", "hospital"), ("school", "school"), ("pharmacy", "pharmacy")]:
            try:
                resp = httpx.get(
                    NOMINATIM_SEARCH_URL,
                    params={
                        "q": query_term,
                        "format": "jsonv2",
                        "limit": 30,
                        "viewbox": viewbox,
                        "bounded": 1,
                    },
                    headers=OVERPASS_HEADERS,
                    timeout=8.0,
                )
                resp.raise_for_status()
                for item in resp.json():
                    oid = item.get("osm_id") or item.get("place_id")
                    if oid in seen_ids or "lat" not in item or "lon" not in item:
                        continue
                    seen_ids.add(oid)
                    raw_type = item.get("type") or amenity_tag
                    mapped_tag = amenity_tag if raw_type in ("yes", "building", "administrative") else raw_type
                    elements.append(
                        {
                            "id": oid,
                            "lat": float(item["lat"]),
                            "lon": float(item["lon"]),
                            "tags": {
                                "amenity": mapped_tag,
                                "name": item.get("name") or item.get("display_name", "").split(",")[0] or amenity_tag.title(),
                            },
                        }
                    )
            except Exception:
                continue
        return elements

    def _fetch_osm06_roads(self, minx: float, miny: float, maxx: float, maxy: float) -> list[dict[str, Any]]:
        """Fallback to official OSM 0.6 /map XML API (tiled 2x2) when Overpass mirrors time out."""
        if (maxx - minx) * (maxy - miny) > 0.04:
            return []
        xs = [minx, (minx + maxx) / 2.0, maxx]
        ys = [miny, (miny + maxy) / 2.0, maxy]
        nodes: dict[str, tuple[float, float]] = {}
        ways: dict[str, tuple[dict[str, str], list[str]]] = {}
        for i in range(2):
            for j in range(2):
                bbox = f"{xs[i]:.5f},{ys[j]:.5f},{xs[i + 1]:.5f},{ys[j + 1]:.5f}"
                try:
                    resp = httpx.get(
                        f"https://api.openstreetmap.org/api/0.6/map?bbox={bbox}",
                        headers={"User-Agent": OVERPASS_HEADERS["User-Agent"]},
                        timeout=15.0,
                    )
                    resp.raise_for_status()
                    root = ET.fromstring(resp.content)
                    for n in root.findall("node"):
                        nodes[n.attrib["id"]] = (float(n.attrib["lon"]), float(n.attrib["lat"]))
                    for w in root.findall("way"):
                        tags = {t.attrib["k"]: t.attrib["v"] for t in w.findall("tag")}
                        if "highway" in tags or "amenity" in tags or "building" in tags:
                            nds = [nd.attrib["ref"] for nd in w.findall("nd")]
                            ways[w.attrib["id"]] = (tags, nds)
                except Exception:
                    continue
        elements: list[dict[str, Any]] = []
        for wid, (tags, nds) in ways.items():
            pts = [{"lon": nodes[nid][0], "lat": nodes[nid][1]} for nid in nds if nid in nodes]
            if len(pts) >= 2:
                elements.append({"id": int(wid), "geometry": pts, "tags": tags})
        return elements

    def _post_overpass(self, query: str) -> dict[str, Any]:
        last_err = ""
        for url in OVERPASS_ENDPOINTS:
            try:
                resp = httpx.post(url, data={"data": query}, headers=OVERPASS_HEADERS, timeout=self.timeout_s)
                resp.raise_for_status()
                data = resp.json()
                if "elements" in data:
                    return data
                last_err = data.get("remark", "Malformed Overpass JSON response")
            except Exception as exc:
                last_err = str(exc)
        raise RuntimeError(f"Overpass API unavailable: {last_err}")

    def _cache_path(self, minx: float, miny: float, maxx: float, maxy: float, mask_key: str) -> Path:
        key = hashlib.md5(f"v2:{minx:.4f},{miny:.4f},{maxx:.4f},{maxy:.4f}:{mask_key}".encode()).hexdigest()
        return self.cache_dir / f"{key}.json"

    def fetch_region_vectors(
        self,
        polygon_wgs84: BaseGeometry,
        include_buildings: bool = True,
        include_roads: bool = True,
        include_amenities: bool = True,
        include_water: bool = True,
    ) -> VectorProviderResult:
        minx, miny, maxx, maxy = polygon_wgs84.bounds
        mask_key = f"{int(include_buildings)}{int(include_roads)}{int(include_amenities)}{int(include_water)}"
        cache_file = self._cache_path(minx, miny, maxx, maxy, mask_key)
        raw_data: dict[str, Any] | None = None
        fetched_at = datetime.now(timezone.utc).isoformat()
        buildings_note = ""

        if cache_file.exists():
            raw_data = json.loads(cache_file.read_text(encoding="utf-8"))
            fetched_at = raw_data.get("_cached_at", fetched_at)
        else:
            elements: list[dict[str, Any]] = []
            osm3s: dict[str, Any] = {}
            core_requested = include_roads or include_amenities or include_water

            if core_requested:
                core_query = self._build_query(
                    minx,
                    miny,
                    maxx,
                    maxy,
                    include_buildings=False,
                    include_roads=include_roads,
                    include_amenities=include_amenities,
                    include_water=include_water,
                )
                try:
                    core_res = self._post_overpass(core_query)
                    elements.extend(core_res.get("elements", []))
                    osm3s = core_res.get("osm3s", {})
                except Exception as exc:
                    fallback_els: list[dict[str, Any]] = []
                    notes: list[str] = []
                    if include_roads or include_buildings:
                        osm06_els = self._fetch_osm06_roads(minx, miny, maxx, maxy)
                        if osm06_els:
                            fallback_els.extend(osm06_els)
                            notes.append("roads/vectors retrieved via OSM 0.6 API")
                    if include_amenities:
                        nom_els = self._fetch_nominatim_amenities(minx, miny, maxx, maxy)
                        if nom_els:
                            fallback_els.extend(nom_els)
                            notes.append("amenities retrieved via bounded OSM Nominatim")
                    if fallback_els:
                        elements.extend(fallback_els)
                        buildings_note = f" Overpass timed out ({exc}); " + " & ".join(notes) + "."
                    else:
                        raise

            if include_buildings and not buildings_note.startswith(" Overpass timed out"):
                bldg_query = self._build_query(
                    minx,
                    miny,
                    maxx,
                    maxy,
                    include_buildings=True,
                    include_roads=False,
                    include_amenities=False,
                    include_water=False,
                )
                try:
                    bldg_res = self._post_overpass(bldg_query)
                    elements.extend(bldg_res.get("elements", []))
                    if not osm3s:
                        osm3s = bldg_res.get("osm3s", {})
                except Exception as exc:
                    if not core_requested:
                        raise
                    buildings_note = f" Buildings sub-query timed out ({exc}); core POIs/roads/water retrieved."

            raw_data = {"elements": elements, "osm3s": osm3s, "_cached_at": fetched_at, "_buildings_note": buildings_note}
            cache_file.write_text(json.dumps(raw_data), encoding="utf-8")

        buildings: list[dict[str, Any]] = []
        roads: list[dict[str, Any]] = []
        amenities: list[dict[str, Any]] = []
        waterbodies: list[dict[str, Any]] = []

        for el in raw_data.get("elements", []):
            tags = el.get("tags", {})
            geom_pts = el.get("geometry")
            if geom_pts and len(geom_pts) >= 2:
                coords = [(p["lon"], p["lat"]) for p in geom_pts]
            elif "center" in el:
                coords = [(el["center"]["lon"], el["center"]["lat"])]
            elif "lon" in el and "lat" in el:
                coords = [(el["lon"], el["lat"])]
            else:
                continue

            if "building" in tags and len(coords) >= 4:
                poly = Polygon(coords if coords[0] == coords[-1] else coords + [coords[0]])
                if poly.is_valid and polygon_wgs84.intersects(poly):
                    buildings.append(
                        {"type": "Feature", "properties": {"id": el.get("id"), "building": tags.get("building")}, "geometry": mapping(poly)}
                    )
            elif "highway" in tags and len(coords) >= 2:
                line = LineString(coords)
                if polygon_wgs84.intersects(line):
                    roads.append(
                        {
                            "type": "Feature",
                            "properties": {"id": el.get("id"), "name": tags.get("name", "Unnamed road"), "highway": tags.get("highway")},
                            "geometry": mapping(line),
                        }
                    )
            elif tags.get("natural") == "water" or "waterway" in tags:
                if len(coords) >= 4 and coords[0] == coords[-1]:
                    g = Polygon(coords)
                else:
                    g = LineString(coords)
                if g.is_valid and polygon_wgs84.buffer(0.02).intersects(g):
                    waterbodies.append(
                        {
                            "type": "Feature",
                            "properties": {
                                "id": el.get("id"),
                                "name": tags.get("name", "Unnamed water feature"),
                                "water_type": tags.get("natural") or tags.get("waterway"),
                            },
                            "geometry": mapping(g),
                        }
                    )
            elif "amenity" in tags or "shop" in tags:
                lon, lat = coords[0]
                pt = Point(lon, lat)
                if polygon_wgs84.buffer(0.02).contains(pt):
                    raw_cat = tags.get("amenity") or ("shop" if "shop" in tags else "other")
                    cat = "hospital" if raw_cat in ("hospital", "clinic", "doctors") else ("school" if raw_cat in ("school", "college") else ("transit" if raw_cat == "bus_station" else raw_cat))
                    amenities.append(
                        {
                            "type": "Feature",
                            "properties": {"id": el.get("id"), "name": tags.get("name", cat.title()), "category": cat, "raw_tag": raw_cat},
                            "geometry": mapping(pt),
                        }
                    )

        osm_ts = raw_data.get("osm3s", {}).get("timestamp_osm_base", fetched_at)
        b_note = raw_data.get("_buildings_note", "")
        prov = DataProvenance(
            source="OpenStreetMap via Overpass API (© OpenStreetMap contributors, ODbL)",
            observation_period=f"OSM base timestamp: {osm_ts}",
            geographic_coverage=f"Bounding box ({minx:.4f}, {miny:.4f}, {maxx:.4f}, {maxy:.4f})",
            method="Live Overpass vector query (core POIs/roads/water split from buildings) with local cache",
            confidence_or_limitation=f"Community-mapped vector coverage; building completeness varies by neighborhood.{b_note}",
            mode="LIVE",
            data_timestamp=osm_ts,
        )
        return VectorProviderResult(
            buildings=buildings,
            roads=roads,
            amenities=amenities,
            waterbodies=waterbodies,
            provenance=prov,
        )
