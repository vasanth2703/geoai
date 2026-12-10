"""Live Planetary Computer STAC satellite data provider (Sentinel-2, Sentinel-1, Copernicus DEM)."""

from __future__ import annotations

from typing import Any

import numpy as np
import planetary_computer
import pystac_client
import rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds as window_from_bounds
from shapely.geometry import box
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shp_transform

from app.providers.base import RasterProviderResult, SatelliteDataProvider
from app.schemas.analysis import DataProvenance
from app.schemas.geometry import utm_epsg_for_lon_lat

MPC_STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"


class PlanetaryComputerSTACProvider(SatelliteDataProvider):
    """Queries Microsoft Planetary Computer STAC for real Sentinel-2, Sentinel-1, and DEM layers."""

    def __init__(self, target_grid: int = 128) -> None:
        self.target_grid = target_grid

    @staticmethod
    def _to_reflectance(arr: np.ndarray, item_dt: Any) -> np.ndarray:
        """Convert Sentinel-2 L2A digital numbers to [0, 1] surface reflectance.

        Scenes from Processing Baseline 04.00+ (2022-01-25 onward) include a +1000
        BOA radiometric offset; subtracting it prevents washed-out indices and dark RGBs.
        """
        out = arr.astype(np.float32)
        has_offset = False
        if item_dt is not None:
            has_offset = (item_dt.year, item_dt.month, item_dt.day) >= (2022, 1, 25)
        if has_offset:
            out = np.maximum(out - 1000.0, 0.0)
        else:
            out = np.maximum(out, 0.0)
        return np.clip(out / 10000.0, 0.0, 1.5)

    @staticmethod
    def _read_cog_window(href: str, bbox_4326: tuple[float, float, float, float], size: int) -> np.ndarray:
        signed_href = planetary_computer.sign(href)
        with rasterio.Env(GDAL_CACHEMAX=16, GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
            with rasterio.open(signed_href) as src:
                src_bounds = transform_bounds("EPSG:4326", src.crs, *bbox_4326)
                win = window_from_bounds(*src_bounds, transform=src.transform)
                arr = src.read(
                    1,
                    window=win,
                    out_shape=(size, size),
                    resampling=Resampling.bilinear,
                    boundless=True,
                    fill_value=0,
                )
                return arr.astype(np.float32)

    def fetch_optical_and_terrain(
        self, polygon_wgs84: BaseGeometry, start_year: int, end_year: int
    ) -> RasterProviderResult:
        bbox = polygon_wgs84.bounds
        try:
            catalog = pystac_client.Client.open(MPC_STAC_URL)
            # Search cloud-free Sentinel-2 scenes for end_year and start_year
            s2_end_search = catalog.search(
                collections=["sentinel-2-l2a"],
                bbox=bbox,
                datetime=f"{end_year}-01-01/{end_year}-12-31",
                query={"eo:cloud_cover": {"lt": 20}},
                max_items=5,
            )
            s2_end_items = list(s2_end_search.items())

            s2_start_search = catalog.search(
                collections=["sentinel-2-l2a"],
                bbox=bbox,
                datetime=f"{start_year}-01-01/{start_year}-12-31",
                query={"eo:cloud_cover": {"lt": 25}},
                max_items=5,
            )
            s2_start_items = list(s2_start_search.items())

            dem_search = catalog.search(collections=["cop-dem-glo-30"], bbox=bbox, max_items=2)
            dem_items = list(dem_search.items())

            s1_search = catalog.search(
                collections=["sentinel-1-rtc"],
                bbox=bbox,
                datetime=f"{max(2023, start_year)}-10-01/{end_year}-12-31",
                max_items=3,
            )
            s1_items = list(s1_search.items())

            if not s2_end_items or not dem_items:
                return RasterProviderResult(
                    available=False,
                    bands={},
                    transform=None,
                    crs_epsg=4326,
                    provenance=DataProvenance(
                        source="Microsoft Planetary Computer STAC",
                        observation_period=f"{start_year}–{end_year}",
                        geographic_coverage=f"BBox {bbox}",
                        method="STAC search (sentinel-2-l2a, cop-dem-glo-30)",
                        confidence_or_limitation="No low-cloud Sentinel-2 or DEM item returned for query window.",
                        mode="LIVE",
                    ),
                    error="No matching STAC items found.",
                )

            s2_end = sorted(s2_end_items, key=lambda x: x.properties.get("eo:cloud_cover", 100))[0]
            s2_start = (
                sorted(s2_start_items, key=lambda x: x.properties.get("eo:cloud_cover", 100))[0]
                if s2_start_items
                else s2_end
            )
            dem_item = dem_items[0]

            g = self.target_grid
            # Read Blue (B02), Green (B03), Red (B04), NIR (B08), SWIR1 (B11) with baseline offset normalization
            b02_e = self._to_reflectance(self._read_cog_window(s2_end.assets["B02"].href, bbox, g), s2_end.datetime)
            b03_e = self._to_reflectance(self._read_cog_window(s2_end.assets["B03"].href, bbox, g), s2_end.datetime)
            b04_e = self._to_reflectance(self._read_cog_window(s2_end.assets["B04"].href, bbox, g), s2_end.datetime)
            b08_e = self._to_reflectance(self._read_cog_window(s2_end.assets["B08"].href, bbox, g), s2_end.datetime)
            b11_e = self._to_reflectance(self._read_cog_window(s2_end.assets["B11"].href, bbox, g), s2_end.datetime)

            b03_s = self._to_reflectance(self._read_cog_window(s2_start.assets["B03"].href, bbox, g), s2_start.datetime)
            b04_s = self._to_reflectance(self._read_cog_window(s2_start.assets["B04"].href, bbox, g), s2_start.datetime)
            b08_s = self._to_reflectance(self._read_cog_window(s2_start.assets["B08"].href, bbox, g), s2_start.datetime)
            b11_s = self._to_reflectance(self._read_cog_window(s2_start.assets["B11"].href, bbox, g), s2_start.datetime)

            eps = 1e-6
            ndvi_end = (b08_e - b04_e) / (b08_e + b04_e + eps)
            ndvi_start = (b08_s - b04_s) / (b08_s + b04_s + eps)
            mndwi_end = (b03_e - b11_e) / (b03_e + b11_e + eps)
            mndwi_start = (b03_s - b11_s) / (b03_s + b11_s + eps)
            ndbi_end = (b11_e - b08_e) / (b11_e + b08_e + eps)
            ndbi_start = (b11_s - b08_s) / (b11_s + b08_s + eps)

            elevation_m = self._read_cog_window(dem_item.assets["data"].href, bbox, g)

            # Also stream exact 30m UTM Bilinear DEM for calibrated landslide terrain derivatives
            dem_utm_30m = None
            dem_utm_transform = None
            dem_utm_epsg = None
            dem_utm_res_m = 30.0
            try:
                c = polygon_wgs84.centroid
                dem_utm_epsg = utm_epsg_for_lon_lat(c.x, c.y)
                to_utm = Transformer.from_crs("EPSG:4326", f"EPSG:{dem_utm_epsg}", always_xy=True)
                ux0, uy0, ux1, uy1 = shp_transform(to_utm.transform, box(*bbox)).bounds
                res_m = max(30.0, max(ux1 - ux0, uy1 - uy0) / 420.0)
                w_utm = max(16, min(420, int(np.ceil((ux1 - ux0) / res_m))))
                h_utm = max(16, min(420, int(np.ceil((uy1 - uy0) / res_m))))
                dem_utm_transform = from_bounds(ux0, uy0, ux1, uy1, w_utm, h_utm)
                dem_utm_res_m = float(res_m)
                signed_dem = planetary_computer.sign(dem_item.assets["data"].href)
                with rasterio.Env(GDAL_CACHEMAX=16, GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
                    with rasterio.open(signed_dem) as dem_src:
                        with WarpedVRT(
                            dem_src,
                            crs=f"EPSG:{dem_utm_epsg}",
                            transform=dem_utm_transform,
                            width=w_utm,
                            height=h_utm,
                            resampling=Resampling.bilinear,
                        ) as vrt:
                            dem_utm_30m = vrt.read(1).astype(np.float32)
            except Exception:
                dem_utm_30m = None

            sar_vv_db = None
            sar_date = "Unavailable"
            if s1_items and "vv" in s1_items[0].assets:
                vv_lin = np.maximum(self._read_cog_window(s1_items[0].assets["vv"].href, bbox, g), 1e-5)
                sar_vv_db = 10.0 * np.log10(vv_lin)
                sar_date = s1_items[0].datetime.strftime("%Y-%m-%d") if s1_items[0].datetime else "Recent"

            minx, miny, maxx, maxy = bbox
            xs = np.linspace(minx, maxx, g)
            ys = np.linspace(maxy, miny, g)
            lon_grid, lat_grid = np.meshgrid(xs, ys)

            end_dt = s2_end.datetime.strftime("%Y-%m-%d") if s2_end.datetime else str(end_year)
            start_dt = s2_start.datetime.strftime("%Y-%m-%d") if s2_start.datetime else str(start_year)

            prov = DataProvenance(
                source="Microsoft Planetary Computer STAC (Sentinel-2 L2A, Copernicus DEM GLO-30, Sentinel-1 RTC)",
                observation_period=f"Start scene: {start_dt} | End scene: {end_dt} | SAR: {sar_date}",
                geographic_coverage=f"AOI BBox ({minx:.4f}, {miny:.4f}, {maxx:.4f}, {maxy:.4f})",
                method=f"COG windowed read ({g}x{g} grid) on scenes {s2_start.id} & {s2_end.id}",
                confidence_or_limitation="10m Sentinel-2 / 30m DEM resampled to analysis window; cloud cover <20% filtered.",
                mode="LIVE",
            )

            bands: dict[str, Any] = {
                "lon_grid": lon_grid,
                "lat_grid": lat_grid,
                "elevation_m": elevation_m,
                "b02_end": b02_e.astype(np.float32),
                "b03_end": b03_e.astype(np.float32),
                "b04_end": b04_e.astype(np.float32),
                "ndvi_start": ndvi_start.astype(np.float32),
                "ndvi_end": ndvi_end.astype(np.float32),
                "ndbi_start": ndbi_start.astype(np.float32),
                "ndbi_end": ndbi_end.astype(np.float32),
                "water_prob_start": np.clip((mndwi_start + 0.15) * 1.4, 0.0, 1.0).astype(np.float32),
                "water_prob_end": np.clip((mndwi_end + 0.15) * 1.4, 0.0, 1.0).astype(np.float32),
            }
            if sar_vv_db is not None:
                bands["sar_vv_db"] = sar_vv_db.astype(np.float32)
            if dem_utm_30m is not None:
                bands["dem_utm_30m"] = dem_utm_30m
                bands["dem_utm_transform"] = dem_utm_transform
                bands["dem_utm_epsg"] = dem_utm_epsg
                bands["dem_utm_res_m"] = dem_utm_res_m

            return RasterProviderResult(
                available=True,
                bands=bands,
                transform={"minx": minx, "miny": miny, "maxx": maxx, "maxy": maxy, "grid_size": g},
                crs_epsg=4326,
                provenance=prov,
            )
        except Exception as exc:
            return RasterProviderResult(
                available=False,
                bands={},
                transform=None,
                crs_epsg=4326,
                provenance=DataProvenance(
                    source="Microsoft Planetary Computer STAC",
                    observation_period=f"{start_year}–{end_year}",
                    geographic_coverage=f"BBox {bbox}",
                    method="STAC query",
                    confidence_or_limitation=f"STAC request failed or timed out: {exc}",
                    mode="LIVE",
                ),
                error=str(exc),
            )
