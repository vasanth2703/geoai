export type SelectionMode = 'point' | 'circle' | 'polygon'
export type AppMode = 'auto' | 'live' | 'demo'

export interface GeoJSONGeometry {
  type: 'Point' | 'LineString' | 'MultiLineString' | 'Polygon' | 'MultiPolygon'
  coordinates: unknown
}

export interface GeometrySelection {
  geometry: GeoJSONGeometry
  radius_m: number
  selection_mode: SelectionMode
  label?: string
}

export interface DataProvenance {
  source: string
  observation_period: string
  geographic_coverage: string
  method: string
  confidence_or_limitation: string
  mode: 'LIVE' | 'DEMONSTRATION'
  data_timestamp: string
}

export interface MapOverlayLayer {
  id: string
  name: string
  category: 'vector' | 'raster_derived' | 'raster_image' | 'boundary' | 'heatmap'
  color: string
  visible: boolean
  geojson: {
    type: 'FeatureCollection'
    features: Array<{
      type: 'Feature'
      properties: Record<string, unknown>
      geometry: GeoJSONGeometry
    }>
  }
  image_data_url?: string | null
  image_bounds?: number[][] | null
  provenance: DataProvenance
}

export interface QueryPlan {
  query_type: string
  geometry_type: string
  analysis_radius_m: number
  required_analyses: string[]
  target_business_type?: string | null
  time_period: { start_year: number; end_year: number }
  output_format: string[]
  planner_mode: string
  reasoning_summary: string
}

export interface AnalysisStage {
  name: string
  status: 'pending' | 'running' | 'completed' | 'skipped' | 'failed'
  detail: string
}

export interface CompositeAssessment {
  title: string
  overall_score: number | null
  methodology: string
  components: Array<{
    factor: string
    weight: number
    raw_value: string
    normalized_score: number
    available: boolean
  }>
  data_availability_pct: number
  confidence_note: string
  disclaimer: string
}

export interface AnalysisResult {
  analysis_id: string
  conversation_id?: string | null
  question: string
  selection?: GeometrySelection | null
  mode: 'LIVE' | 'DEMONSTRATION' | 'HYBRID'
  plan: QueryPlan
  geometry_summary: Record<string, unknown>
  metrics: Record<string, unknown>
  overlays: MapOverlayLayer[]
  provenance: DataProvenance[]
  structured_report: {
    location_overview: Record<string, unknown>
    historical_land_intelligence: Record<string, unknown>
    environmental_analysis: Record<string, unknown>
    accessibility: Record<string, unknown>
    summary: {
      positive_indicators: string[]
      risk_indicators: string[]
      missing_information: string[]
      recommended_further_checks: string[]
    }
  }
  composite_assessment: CompositeAssessment | null
  explanation: string
  created_at: string
}

export interface JobStatusResponse {
  job_id: string
  status: 'queued' | 'running' | 'completed' | 'failed'
  progress_pct: number
  current_stage: string
  stages: AnalysisStage[]
  result: AnalysisResult | null
  session?: {
    conversation_id: string
    messages: Array<{ role: 'user' | 'assistant'; text: string }>
  } | null
  error: string | null
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  regionBadge?: string
  ragCached?: boolean
  plan?: QueryPlan
  result?: AnalysisResult
  timestamp: string
}

export interface ChennaiPreset {
  id: string
  name: string
  state?: string
  center: [number, number]
  zoom: number
  bbox_wgs84?: [number, number, number, number]
  description: string
  sample_polygon: GeoJSONGeometry
  overture_cached?: boolean
  ms_buildings_cached?: boolean
  neon_cached?: boolean
  cached_counts?: Record<string, number>
}

export interface SavedLocationItem {
  id: string
  label: string
  geometry: GeoJSONGeometry
  radius_m: number
  selection_mode: SelectionMode
  created_at: string
}

export interface RecentJobItem {
  job_id: string
  status: string
  progress_pct: number
  current_stage: string
  title?: string
  question: string
  created_at: string
}

export interface HealthResponse {
  status: string
  app: string
  mode: string
  database_backend: string
  services: Record<string, { available: boolean; detail: string }>
}
