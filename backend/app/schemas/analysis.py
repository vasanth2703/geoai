"""Structured analysis result, data provenance, and async job schemas."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field

from app.schemas.geometry import GeometrySelection
from app.schemas.planner import QueryPlan


class DataProvenance(BaseModel):
    """Mandatory provenance attached to every spatial metric or layer."""

    source: str
    observation_period: str
    geographic_coverage: str
    method: str
    confidence_or_limitation: str
    mode: Literal["LIVE", "DEMONSTRATION"] = "DEMONSTRATION"
    data_timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class AnalysisStage(BaseModel):
    name: str
    status: Literal["pending", "running", "completed", "skipped", "failed"] = "pending"
    detail: str = ""


class MapOverlayLayer(BaseModel):
    id: str
    name: str
    category: Literal["vector", "raster_derived", "raster_image", "boundary", "heatmap"]
    color: str
    visible: bool = True
    geojson: dict[str, Any] = Field(default_factory=lambda: {"type": "FeatureCollection", "features": []})
    image_data_url: str | None = None
    image_bounds: list[list[float]] | None = None
    provenance: DataProvenance


class ScoreComponent(BaseModel):
    factor: str
    weight: float
    raw_value: str
    normalized_score: float
    available: bool = True


class CompositeAssessment(BaseModel):
    """Transparent scoring methodology — never presented as legal clearance."""

    title: str
    overall_score: float | None = None
    methodology: str
    components: list[ScoreComponent]
    data_availability_pct: float
    confidence_note: str
    disclaimer: str = (
        "Exploratory geospatial intelligence only; does not constitute legal land-title "
        "clearance, statutory FTL certification, or engineering flood insurance underwriting."
    )


class AnalysisResult(BaseModel):
    analysis_id: str
    conversation_id: str | None = None
    question: str
    selection: GeometrySelection | None = None
    mode: Literal["LIVE", "DEMONSTRATION", "HYBRID"]
    plan: QueryPlan
    geometry_summary: dict[str, Any]
    metrics: dict[str, Any]
    overlays: list[MapOverlayLayer]
    provenance: list[DataProvenance]
    structured_report: dict[str, Any]
    composite_assessment: CompositeAssessment | None = None
    explanation: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class JobStatusResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    progress_pct: int = Field(ge=0, le=100)
    current_stage: str
    stages: list[AnalysisStage]
    result: AnalysisResult | None = None
    session: dict[str, Any] | None = None
    error: str | None = None


class PlanRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1500)
    selection: GeometrySelection
    comparison_selection: GeometrySelection | None = None


class ExecuteRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1500)
    selection: GeometrySelection
    comparison_selection: GeometrySelection | None = None
    history: list[dict[str, str]] = Field(default_factory=list)
    conversation_id: str | None = Field(default=None, max_length=64)
    mode_override: Literal["auto", "live", "demo"] | None = None
    plan: QueryPlan | None = None


class AssistantChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1500)
    selection: GeometrySelection | None = None
    comparison_selection: GeometrySelection | None = None
    history: list[dict[str, str]] = Field(default_factory=list)
    conversation_id: str | None = Field(default=None, max_length=64)
    previous_analysis_id: str | None = Field(default=None, max_length=64)
    mode_override: Literal["auto", "live", "demo"] | None = None
