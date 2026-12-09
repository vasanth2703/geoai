"""Application configuration and external provider readiness checks."""

from pathlib import Path
from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime settings loaded from .env.local, .env, or process environment."""

    model_config = SettingsConfigDict(
        env_file=(str(BASE_DIR / ".env.local"), str(BASE_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    geoai_mode: Literal["auto", "live", "demo"] = "auto"
    geoai_default_city: str = "chennai"
    geoai_cache_dir: str = str(BASE_DIR / "data" / "cache")

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Neon Postgres (pooled for app queries, unpooled/direct for schema DDL)
    database_url: str = ""
    database_url_unpooled: str = ""

    # Neon Branch metadata
    neon_branch: str = ""
    neon_branch_id: str = ""

    # Neon Auth (Managed Better Auth)
    neon_auth_base_url: str = ""
    neon_auth_jwks_url: str = ""

    # Neon AI Gateway
    neon_ai_gateway_base_url: str = ""
    neon_ai_gateway_token: str = ""
    neon_ai_gateway_model: str = "gemini-2.5-flash"

    # Neon Object Storage (S3-compatible, path-style)
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_endpoint_url_s3: str = ""
    aws_region: str = "ap-southeast-1"
    neon_storage_bucket: str = "uploads"

    # Neon Functions
    neon_function_host_suffix: str = ""

    # Neon Realtime
    neon_realtime_url: str = ""
    neon_realtime_secret: str = ""

    # Optional external EO / automation
    copernicus_client_id: str = ""
    copernicus_client_secret: str = ""
    gee_service_account_json: str = ""
    n8n_webhook_url: str = ""

    max_analysis_area_km2: float = 100.0
    max_polygon_vertices: int = 500
    restrict_to_target_regions: bool = False
    auto_download_uncached_footprints: bool = True
    enable_sam2_geotiff: bool = False
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,https://geoai.verditinn.com"
    rate_limit_per_minute: int = 60

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key.strip())

    @property
    def ai_gateway_configured(self) -> bool:
        return bool(self.neon_ai_gateway_base_url.strip() and self.neon_ai_gateway_token.strip())

    @property
    def postgis_configured(self) -> bool:
        return bool(self.database_url.strip())

    @property
    def object_storage_configured(self) -> bool:
        return bool(
            self.aws_access_key_id.strip()
            and self.aws_secret_access_key.strip()
            and self.aws_endpoint_url_s3.strip()
        )

    @property
    def neon_auth_configured(self) -> bool:
        return bool(self.neon_auth_base_url.strip() and self.neon_auth_jwks_url.strip())

    @property
    def neon_functions_configured(self) -> bool:
        return bool(self.neon_branch_id.strip() and self.neon_function_host_suffix.strip())

    @property
    def neon_realtime_configured(self) -> bool:
        return bool(self.neon_realtime_url.strip() and self.neon_realtime_secret.strip())

    def neon_function_url(self, slug: str = "hello") -> str | None:
        if not self.neon_functions_configured:
            return None
        return f"https://{self.neon_branch_id}-{slug}{self.neon_function_host_suffix}"

    @property
    def gee_configured(self) -> bool:
        return bool(self.gee_service_account_json.strip())

    def service_status(self) -> dict[str, dict[str, str | bool]]:
        """Expose non-sensitive readiness info for UI diagnostics."""
        return {
            "neon_postgres": {
                "available": self.postgis_configured,
                "detail": "Pooled + Direct URLs configured" if self.postgis_configured else "Missing DATABASE_URL.",
            },
            "neon_auth": {
                "available": self.neon_auth_configured,
                "detail": "Managed Better Auth + JWKS configured" if self.neon_auth_configured else "Missing NEON_AUTH_* vars.",
            },
            "neon_ai_gateway": {
                "available": self.ai_gateway_configured,
                "detail": "Branch AI Gateway configured" if self.ai_gateway_configured else "Missing NEON_AI_GATEWAY_* vars.",
            },
            "neon_object_storage": {
                "available": self.object_storage_configured,
                "detail": f"S3 bucket '{self.neon_storage_bucket}' configured" if self.object_storage_configured else "Missing AWS_* S3 vars.",
            },
            "neon_functions": {
                "available": self.neon_functions_configured,
                "detail": self.neon_function_url("hello") or "Missing NEON_FUNCTION_HOST_SUFFIX.",
            },
            "neon_realtime": {
                "available": self.neon_realtime_configured,
                "detail": "Realtime WS + secret configured" if self.neon_realtime_configured else "Missing NEON_REALTIME_* vars.",
            },
            "gemini_direct": {
                "available": self.gemini_configured,
                "detail": "Configured" if self.gemini_configured else "Optional direct key not set.",
            },
            "osm_overpass": {
                "available": self.geoai_mode != "demo",
                "detail": "Public Overpass API enabled in live/auto mode.",
            },
            "planetary_computer_stac": {
                "available": self.geoai_mode != "demo",
                "detail": "Public STAC endpoint (Sentinel-2 / Sentinel-1 / Copernicus DEM) available without keys.",
            },
            "alphaearth_gee": {
                "available": self.gee_configured,
                "detail": "Configured" if self.gee_configured else "Missing GEE_SERVICE_ACCOUNT_JSON.",
            },
        }


settings = Settings()
