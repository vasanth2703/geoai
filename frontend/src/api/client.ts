import type {
  AnalysisResult,
  AppMode,
  ChennaiPreset,
  GeometrySelection,
  HealthResponse,
  JobStatusResponse,
  QueryPlan,
  RecentJobItem,
  SavedLocationItem,
} from '../types/geoai'

const rawApiBase = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim().replace(/\/+$/, '') || ''
const BASE_URL = rawApiBase ? (rawApiBase.endsWith('/api') ? rawApiBase : `${rawApiBase}/api`) : '/api'

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  })
  if (!res.ok) {
    const errBody = await res.text()
    throw new Error(errBody || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

export const apiClient = {
  getHealth: () => jsonFetch<HealthResponse>(`${BASE_URL}/health`),

  getLayersAndPresets: () =>
    jsonFetch<{
      models: Array<Record<string, unknown>>
      presets: ChennaiPreset[]
      regions?: ChennaiPreset[]
      region_scope_footnote?: string
      basemap_policy?: string
      available_layers: Array<{ id: string; name: string; type: string }>
    }>(`${BASE_URL}/layers`),

  getRecentAnalyses: () =>
    jsonFetch<{ items: RecentJobItem[] }>(`${BASE_URL}/analysis/recent`),

  getSavedLocations: () =>
    jsonFetch<{ items: SavedLocationItem[] }>(`${BASE_URL}/saved-locations`),

  saveLocation: (label: string, selection: GeometrySelection) =>
    jsonFetch<{ item: SavedLocationItem }>(`${BASE_URL}/saved-locations`, {
      method: 'POST',
      body: JSON.stringify({ label, selection }),
    }),

  planQuery: (question: string, selection: GeometrySelection, comparison_selection?: GeometrySelection | null) =>
    jsonFetch<{ plan: QueryPlan }>(`${BASE_URL}/analysis/plan`, {
      method: 'POST',
      body: JSON.stringify({ question, selection, comparison_selection: comparison_selection || null }),
    }),

  startChatJob: (
    question: string,
    selection: GeometrySelection | null,
    modeOverride: AppMode,
    comparisonSelection?: GeometrySelection | null,
    history: Array<{ role: string; text: string }> = [],
    conversationId?: string,
    previousAnalysisId?: string,
  ) =>
    jsonFetch<{
      async: boolean
      rag_cached?: boolean
      conversation_id?: string
      job_id: string
      plan: QueryPlan
      acknowledgement?: string
      result?: AnalysisResult
    }>(
      `${BASE_URL}/assistant/chat?async_job=true`,
      {
        method: 'POST',
        body: JSON.stringify({
          question,
          selection,
          comparison_selection: comparisonSelection || null,
          history,
          conversation_id: conversationId || null,
          previous_analysis_id: previousAnalysisId || null,
          mode_override: modeOverride,
        }),
      },
    ),

  pollJob: (jobId: string) => jsonFetch<JobStatusResponse>(`${BASE_URL}/analysis/${jobId}`),

  deleteAnalysisJob: (jobId: string) =>
    jsonFetch<{ deleted: boolean; job_id: string }>(`${BASE_URL}/analysis/${jobId}`, { method: 'DELETE' }),

  renameAnalysisJob: (jobId: string, title: string) =>
    jsonFetch<{ renamed: boolean; job_id: string; title: string }>(`${BASE_URL}/analysis/${jobId}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    }),

  getConversationSession: (conversationId: string) =>
    jsonFetch<{
      conversation_id: string
      latest_job_id?: string
      latest_selection?: GeometrySelection | null
      latest_result?: AnalysisResult | null
      messages: Array<{ role: 'user' | 'assistant'; text: string }>
    }>(`${BASE_URL}/assistant/session/${conversationId}`),

  getPdfReportUrl: (analysisId: string) => `${BASE_URL}/analysis/${analysisId}/report.pdf`,

  uploadReportToNeonStorage: (analysisId: string) =>
    jsonFetch<{ uploaded: boolean; bucket: string; key: string; presigned_url: string }>(
      `${BASE_URL}/neon/storage/${analysisId}/upload-report`,
      { method: 'POST' },
    ),

  sealRealtimeJobsQuery: () => jsonFetch<Record<string, unknown>>(`${BASE_URL}/neon/realtime/seal`, { method: 'POST' }),

  sendViaN8n: (analysisId: string, email?: string) =>
    jsonFetch<{ dispatched: boolean; reason?: string; status_code?: number }>(
      `${BASE_URL}/analysis/${analysisId}/send-n8n${email ? `?email=${encodeURIComponent(email)}` : ''}`,
      { method: 'POST' },
    ),
}
