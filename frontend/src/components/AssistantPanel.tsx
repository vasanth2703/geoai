import { type ReactNode, useMemo, useState } from 'react'
import * as turf from '@turf/turf'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileDown,
  Loader2,
  MapPin,
  Send,
  Sparkles,
  Webhook,
  X,
} from 'lucide-react'
import { apiClient } from '../api/client'
import { utmEpsgLabel } from './MapWorkspace'
import type { AnalysisResult, ChatMessage, GeometrySelection, JobStatusResponse } from '../types/geoai'

interface AssistantPanelProps {
  collapsed: boolean
  onToggleCollapse: () => void
  conversationId: string
  selection: GeometrySelection | null
  onClearSelection: () => void
  messages: ChatMessage[]
  activeJob: JobStatusResponse | null
  latestResult: AnalysisResult | null
  isRunning: boolean
  onSendQuestion: (question: string, regionBadge?: string) => void
}

function renderInlineRichText(line: string) {
  // Parse **bold** and `highlight` spans without exposing raw markdown symbols
  const tokens = line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g)
  return tokens.map((tok, idx) => {
    if (tok.startsWith('**') && tok.endsWith('**') && tok.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-slate-900">
          {tok.slice(2, -2)}
        </strong>
      )
    }
    if (tok.startsWith('`') && tok.endsWith('`') && tok.length > 2) {
      return (
        <span key={idx} className="rounded bg-slate-200/70 px-1 py-0.5 font-mono text-[11px] text-slate-800">
          {tok.slice(1, -1)}
        </span>
      )
    }
    return tok
  })
}

function FormattedResponse({ text, isUser }: { text: string; isUser: boolean }) {
  if (isUser) {
    return <div className="whitespace-pre-wrap leading-relaxed">{text}</div>
  }
  const lines = text.split(/\r?\n/)
  const elements: ReactNode[] = []
  let bullets: string[] = []

  const flushBullets = (keyPrefix: string) => {
    if (bullets.length === 0) return
    elements.push(
      <ul key={`${keyPrefix}_ul`} className="my-1.5 space-y-1 pl-4 text-slate-700 list-disc marker:text-teal-600">
        {bullets.map((item, i) => (
          <li key={i} className="leading-relaxed">
            {renderInlineRichText(item)}
          </li>
        ))}
      </ul>,
    )
    bullets = []
  }

  lines.forEach((rawLine, idx) => {
    const trimmed = rawLine.trim()
    if (!trimmed) {
      flushBullets(`empty_${idx}`)
      return
    }
    const bulletMatch = trimmed.match(/^(?:[-*•]|\d+\.)\s+(.*)$/)
    if (bulletMatch) {
      bullets.push(bulletMatch[1])
      return
    }
    flushBullets(`line_${idx}`)

    const headingMatch = trimmed.match(/^#{1,4}\s+(.*)$/)
    if (headingMatch) {
      elements.push(
        <h4 key={idx} className="mt-2.5 mb-1 text-[11px] font-semibold uppercase tracking-wide text-teal-800">
          {headingMatch[1].replace(/\*\*/g, '')}
        </h4>,
      )
      return
    }

    elements.push(
      <p key={idx} className="my-1 leading-relaxed text-slate-800">
        {renderInlineRichText(trimmed)}
      </p>,
    )
  })
  flushBullets('end')

  return <div className="space-y-0.5 text-xs">{elements}</div>
}

interface LandslideMetricsView {
  available?: boolean
  susceptibility_band?: string
  mean_susceptibility_index?: number
  max_susceptibility_index?: number
  low_susceptibility_pct?: number
  moderate_susceptibility_pct?: number
  high_susceptibility_pct?: number
  exposed_roads_km_high_risk?: number
  exposed_buildings_high_risk?: number
  exposed_buildings_moderate_risk?: number
  safe_buildings_count?: number
  max_slope_deg_30m?: number
  top_drivers?: Record<string, number>
}

const DRIVER_LABELS: Record<string, string> = {
  Slope_1: 'Slope Angle (°)',
  elev_1: 'Elevation (m)',
  droad_1: 'Road Proximity (m)',
  eastness: 'Eastness (sin Aspect)',
  northness: 'Northness (cos Aspect)',
  pcurv_1: 'Profile Curvature',
  planc_1: 'Plan Curvature',
}

function LandslideVisualSummary({ ls }: { ls: LandslideMetricsView }) {
  if (!ls?.available) return null
  const low = Number(ls.low_susceptibility_pct ?? 0)
  const mod = Number(ls.moderate_susceptibility_pct ?? 0)
  const hi = Number(ls.high_susceptibility_pct ?? 0)
  const dangerBldg = Number(ls.exposed_buildings_high_risk ?? 0) + Number(ls.exposed_buildings_moderate_risk ?? 0)
  const safeBldg = Number(ls.safe_buildings_count ?? 0)
  const drivers = Object.entries(ls.top_drivers || {}).sort((a, b) => b[1] - a[1]).slice(0, 5)

  return (
    <div className="mt-2.5 space-y-2.5 rounded-xl border border-slate-200 bg-white p-2.5 text-[11px]">
      <div className="flex items-center justify-between">
        <span className="font-semibold text-slate-800">Terrain Susceptibility Distribution</span>
        <span
          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
            ls.susceptibility_band === 'High'
              ? 'bg-rose-100 text-rose-800'
              : ls.susceptibility_band === 'Moderate'
                ? 'bg-amber-100 text-amber-800'
                : 'bg-emerald-100 text-emerald-800'
          }`}
        >
          {ls.susceptibility_band} (Mean {ls.mean_susceptibility_index} • Peak {ls.max_susceptibility_index})
        </span>
      </div>

      {/* Stacked Risk Bar */}
      <div>
        <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-100">
          {low > 0 && <div className="bg-emerald-500" style={{ width: `${low}%` }} title={`Low: ${low}%`} />}
          {mod > 0 && <div className="bg-amber-400" style={{ width: `${mod}%` }} title={`Moderate: ${mod}%`} />}
          {hi > 0 && <div className="bg-rose-500" style={{ width: `${hi}%` }} title={`High: ${hi}%`} />}
        </div>
        <div className="mt-1 flex justify-between text-[10px] text-slate-600">
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-emerald-500" />Low {low}%</span>
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-amber-400" />Mod {mod}%</span>
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-rose-500" />High {hi}%</span>
        </div>
      </div>

      {/* Building Danger vs Safe + Road Exposure KPIs */}
      <div className="grid grid-cols-3 gap-1.5 text-center">
        <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-1.5 py-1">
          <p className="text-[10px] text-emerald-800">Safe Bldgs</p>
          <p className="text-xs font-bold text-emerald-900">{safeBldg}</p>
        </div>
        <div className="rounded-lg border border-rose-200 bg-rose-50/70 px-1.5 py-1">
          <p className="text-[10px] text-rose-800">Danger/Caution</p>
          <p className="text-xs font-bold text-rose-900">{dangerBldg}</p>
        </div>
        <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-1.5 py-1">
          <p className="text-[10px] text-amber-900">Exposed Roads</p>
          <p className="text-xs font-bold text-amber-950">{ls.exposed_roads_km_high_risk ?? 0} km</p>
        </div>
      </div>

      {/* RF Model Feature Importance Bars */}
      {drivers.length > 0 && (
        <div className="space-y-1 border-t border-slate-100 pt-2">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Top Model Terrain Drivers</p>
          {drivers.map(([k, v]) => (
            <div key={k} className="flex items-center gap-2 text-[10px]">
              <span className="w-28 shrink-0 truncate text-slate-700">{DRIVER_LABELS[k] || k}</span>
              <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                <div className="h-full rounded-full bg-teal-600" style={{ width: `${Math.min(100, Math.round(v * 200))}%` }} />
              </div>
              <span className="w-9 text-right font-mono text-slate-600">{Math.round(v * 100)}%</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

interface BuildingMetricsView {
  building_count?: number
  building_density_per_km2?: number
  vector_built_coverage_pct?: number
  satellite_ndbi_built_proxy_pct?: number | null
  source_contributions?: {
    osm_unique?: number
    overture_unique?: number
    ms_buildings_unique?: number
  }
}

interface GeneralMetricsView {
  building_density?: BuildingMetricsView
  landcover?: { available?: boolean; class_percentages?: Record<string, number> }
  elevation?: { available?: boolean; min_m?: number; mean_m?: number; max_m?: number }
  slope?: { available?: boolean; mean_slope_deg?: number; max_slope_deg?: number }
  road_accessibility?: { road_density_km_per_km2?: number; nearest_road_m?: number }
  nearby_amenities?: {
    schools?: { count?: number }
    hospitals?: { count?: number }
  }
}

function GeneralVisualSummary({ metrics }: { metrics?: Record<string, unknown> }) {
  if (!metrics) return null
  const m = metrics as GeneralMetricsView
  const bldg = m.building_density
  const lc = m.landcover?.available ? m.landcover.class_percentages : undefined
  const elev = m.elevation?.available ? m.elevation : undefined
  const slope = m.slope?.available ? m.slope : undefined
  const road = m.road_accessibility
  const fac = m.nearby_amenities

  if (!bldg && !lc && !elev && !road) return null

  const osmCnt = Number(bldg?.source_contributions?.osm_unique ?? 0)
  const ovCnt = Number(bldg?.source_contributions?.overture_unique ?? 0)
  const msCnt = Number(bldg?.source_contributions?.ms_buildings_unique ?? 0)
  const contribTotal = Math.max(1, osmCnt + ovCnt + msCnt)

  return (
    <div className="mt-2.5 space-y-2.5 rounded-xl border border-slate-200 bg-white p-2.5 text-[11px]">
      {bldg && bldg.building_count !== undefined && (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-slate-800">Building Footprint Fusion Breakdown</span>
            <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[10px] font-semibold text-teal-800">
              {Number(bldg.building_count).toLocaleString()} total
            </span>
          </div>
          <div className="grid grid-cols-3 gap-1.5 text-center">
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-1.5 py-1">
              <p className="text-[10px] text-slate-500">Density</p>
              <p className="text-xs font-bold text-slate-900">{bldg.building_density_per_km2}/km²</p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-1.5 py-1">
              <p className="text-[10px] text-slate-500">Footprint %</p>
              <p className="text-xs font-bold text-slate-900">{bldg.vector_built_coverage_pct}%</p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-1.5 py-1">
              <p className="text-[10px] text-slate-500">NDBI Built</p>
              <p className="text-xs font-bold text-slate-900">
                {bldg.satellite_ndbi_built_proxy_pct != null ? `${bldg.satellite_ndbi_built_proxy_pct}%` : 'N/A'}
              </p>
            </div>
          </div>

          {osmCnt + ovCnt + msCnt > 0 && (
            <div>
              <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
                {osmCnt > 0 && <div className="bg-teal-600" style={{ width: `${(osmCnt / contribTotal) * 100}%` }} title={`OSM: ${osmCnt}`} />}
                {ovCnt > 0 && <div className="bg-sky-600" style={{ width: `${(ovCnt / contribTotal) * 100}%` }} title={`Overture: ${ovCnt}`} />}
                {msCnt > 0 && <div className="bg-violet-600" style={{ width: `${(msCnt / contribTotal) * 100}%` }} title={`MS ML: ${msCnt}`} />}
              </div>
              <div className="mt-1 flex flex-wrap justify-between gap-2 text-[10px] text-slate-600">
                <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-teal-600" />OSM {osmCnt.toLocaleString()}</span>
                <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-sky-600" />Overture {ovCnt.toLocaleString()}</span>
                <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-violet-600" />MS ML {msCnt.toLocaleString()}</span>
              </div>
            </div>
          )}
        </div>
      )}

      {lc && (
        <div className="space-y-1 border-t border-slate-100 pt-2">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Sentinel-2 Land Cover Mix</p>
          <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
            <div className="bg-emerald-500" style={{ width: `${lc.vegetation ?? 0}%` }} />
            <div className="bg-slate-600" style={{ width: `${lc.built_up ?? 0}%` }} />
            <div className="bg-amber-400" style={{ width: `${lc.bare_land ?? 0}%` }} />
            <div className="bg-sky-500" style={{ width: `${lc.water ?? 0}%` }} />
          </div>
          <div className="flex flex-wrap justify-between gap-2 text-[10px] text-slate-600">
            <span>Veg {lc.vegetation ?? 0}%</span>
            <span>Built {lc.built_up ?? 0}%</span>
            <span>Bare {lc.bare_land ?? 0}%</span>
            <span>Water {lc.water ?? 0}%</span>
          </div>
        </div>
      )}

      {(elev || slope || road || fac) && (
        <div className="grid grid-cols-2 gap-1.5 border-t border-slate-100 pt-2 text-[10px]">
          {elev && (
            <div className="rounded-lg bg-slate-50 px-2 py-1 text-slate-700">
              <span className="text-slate-500">Elevation:</span> <b>{elev.min_m}–{elev.max_m} m</b> (mean {elev.mean_m} m)
            </div>
          )}
          {slope && (
            <div className="rounded-lg bg-slate-50 px-2 py-1 text-slate-700">
              <span className="text-slate-500">Slope:</span> <b>{slope.mean_slope_deg}°</b> avg (peak {slope.max_slope_deg}°)
            </div>
          )}
          {road && (
            <div className="rounded-lg bg-slate-50 px-2 py-1 text-slate-700">
              <span className="text-slate-500">Roads:</span> <b>{road.road_density_km_per_km2} km/km²</b> (nearest {road.nearest_road_m} m)
            </div>
          )}
          {fac && (
            <div className="rounded-lg bg-slate-50 px-2 py-1 text-slate-700">
              <span className="text-slate-500">Facilities:</span> <b>{fac.schools?.count ?? 0}</b> schools • <b>{fac.hospitals?.count ?? 0}</b> hospitals
            </div>
          )}
        </div>
      )}
    </div>
  )
}

const SUGGESTED_QUESTIONS = [
  'Assess landslide susceptibility, terrain drivers, and exposed roads/buildings.',
  'Is this a suitable location to buy a residential plot?',
  'Is this a good place to open a pharmacy?',
  'Has urban development increased since 2018?',
  'How many schools and hospitals are within 2 km?',
]

export function AssistantPanel({
  collapsed,
  onToggleCollapse,
  conversationId,
  selection,
  onClearSelection,
  messages,
  activeJob,
  latestResult,
  isRunning,
  onSendQuestion,
}: AssistantPanelProps) {
  const [input, setInput] = useState('')
  const [activeTab, setActiveTab] = useState<'chat' | 'report' | 'sources'>('chat')
  const [n8nStatus, setN8nStatus] = useState<string | null>(null)
  const [storageStatus, setStorageStatus] = useState<{ text: string; url?: string } | null>(null)

  const attachedRegion = useMemo(() => {
    if (!selection) return null
    try {
      if (selection.geometry.type === 'Point') {
        const [lon, lat] = selection.geometry.coordinates as [number, number]
        const areaKm2 = (Math.PI * selection.radius_m * selection.radius_m) / 1_000_000
        return {
          title: `Point (${selection.radius_m}m)`,
          area: `${areaKm2.toFixed(2)} km²`,
          coords: `${lat.toFixed(4)}°N, ${lon.toFixed(4)}°E`,
          crs: utmEpsgLabel(lon, lat),
        }
      }
      const feat = { type: 'Feature', properties: {}, geometry: selection.geometry } as never
      const areaKm2 = turf.area(feat) / 1_000_000
      const [lon, lat] = turf.centroid(feat).geometry.coordinates
      return {
        title: selection.label || (selection.selection_mode === 'circle' ? 'Circle AOI' : 'Polygon AOI'),
        area: `${areaKm2.toFixed(2)} km²`,
        coords: `${lat.toFixed(4)}°N, ${lon.toFixed(4)}°E`,
        crs: utmEpsgLabel(lon, lat),
      }
    } catch {
      return null
    }
  }, [selection])

  const regionBadgeText = attachedRegion
    ? `${attachedRegion.title} • ${attachedRegion.area} • ${attachedRegion.coords} • EPSG:4326→${attachedRegion.crs}`
    : undefined

  if (collapsed) {
    return (
      <aside className="flex h-full w-12 flex-col items-center border-l border-slate-200 bg-white py-3">
        <button
          onClick={onToggleCollapse}
          className="rounded-lg p-2 text-slate-600 hover:bg-slate-100"
          title="Expand AI Assistant"
        >
          <ChevronLeft className="h-4 w-4" />
        </button>
        <Sparkles className="mt-4 h-4 w-4 text-teal-700" />
      </aside>
    )
  }

  const canChat = Boolean(selection || latestResult)

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!input.trim() || !canChat || isRunning) return
    onSendQuestion(input.trim(), regionBadgeText)
    setInput('')
  }

  const handleN8n = async () => {
    if (!latestResult) return
    setN8nStatus('Sending...')
    try {
      const res = await apiClient.sendViaN8n(latestResult.analysis_id)
      setN8nStatus(res.dispatched ? 'Dispatched to n8n!' : res.reason || 'n8n not configured')
    } catch (err) {
      setN8nStatus(err instanceof Error ? err.message : 'n8n dispatch failed')
    }
  }

  const handleSaveToNeonStorage = async () => {
    if (!latestResult) return
    setStorageStatus({ text: 'Uploading PDF to Neon Object Storage...' })
    try {
      const res = await apiClient.uploadReportToNeonStorage(latestResult.analysis_id)
      setStorageStatus({ text: `Saved to bucket '${res.bucket}' (${res.key})`, url: res.presigned_url })
    } catch (err) {
      setStorageStatus({ text: err instanceof Error ? err.message : 'Upload failed' })
    }
  }

  return (
    <aside className="flex h-full w-[420px] shrink-0 flex-col border-l border-slate-200 bg-white">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 shrink-0 text-teal-700" />
          <div>
            <h2 className="text-sm font-semibold leading-tight text-slate-900">AI Spatial Analyst</h2>
            <p className="text-[10px] font-medium text-teal-700">
              Landslide Impact and Terrain Intelligence System
            </p>
            <p className="font-mono text-[9px] text-slate-400">Session: {conversationId}</p>
          </div>
        </div>
        <div className="flex items-center gap-1">
          {latestResult && (
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                latestResult.mode === 'LIVE'
                  ? 'bg-emerald-50 text-emerald-700'
                  : latestResult.mode === 'HYBRID'
                    ? 'bg-sky-50 text-sky-700'
                    : 'bg-amber-50 text-amber-700'
              }`}
            >
              {latestResult.mode}
            </span>
          )}
          <button
            onClick={onToggleCollapse}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
            title="Collapse panel"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex border-b border-slate-100 px-3 pt-2 text-xs font-medium">
        {(['chat', 'report', 'sources'] as const).map((tab) => (
          <button
            key={tab}
            onClick={() => setActiveTab(tab)}
            className={`border-b-2 px-3 pb-2 capitalize transition ${
              activeTab === tab
                ? 'border-teal-700 text-teal-800'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            {tab === 'chat' ? 'Conversation' : tab === 'report' ? 'Structured Report' : 'Evidence & Sources'}
          </button>
        ))}
      </div>

      {/* Main Content */}
      <div className="flex-1 overflow-y-auto p-3.5">
        {activeTab === 'chat' && (
          <div className="space-y-3">
            {messages.length === 0 && (
              <div className="rounded-xl border border-slate-100 bg-slate-50 p-3">
                <p className="text-[10px] font-semibold uppercase tracking-wide text-teal-700">
                  Landslide Impact and Terrain Intelligence System
                </p>
                <p className="mt-1 text-xs font-medium text-slate-800">
                  Ask questions about any place. Let GeoAI investigate the Earth.
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Select a location on the map, then click a prompt or ask your own question.
                </p>
                <div className="mt-3 flex flex-col gap-1.5">
                  {SUGGESTED_QUESTIONS.map((q) => (
                    <button
                      key={q}
                      disabled={!selection || isRunning}
                      onClick={() => onSendQuestion(q, regionBadgeText)}
                      className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-left text-[11px] text-slate-700 transition hover:border-teal-500 hover:text-teal-800 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`rounded-xl p-3 text-xs ${
                  msg.role === 'user'
                    ? 'ml-8 bg-teal-700 text-white'
                    : 'border border-slate-200 bg-slate-50 text-slate-800'
                }`}
              >
                {msg.role === 'user' && msg.regionBadge && (
                  <div className="mb-1.5 flex items-center gap-1 rounded-md bg-teal-800/70 px-2 py-1 font-mono text-[10px] text-teal-50">
                    <MapPin className="h-3 w-3 shrink-0" />
                    <span className="truncate">{msg.regionBadge}</span>
                  </div>
                )}
                {msg.ragCached && (
                  <div className="mb-1.5 inline-flex items-center gap-1 rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-semibold text-sky-800">
                    Spatial RAG Session Memory ({conversationId})
                  </div>
                )}
                {msg.plan && !msg.ragCached && (
                  <div className="mb-2 rounded-lg border border-teal-100 bg-white p-2 text-[11px]">
                    <p className="font-semibold text-teal-800">
                      Query Plan ({msg.plan.query_type} • {msg.plan.planner_mode})
                    </p>
                    <p className="mt-0.5 text-slate-600">{msg.plan.reasoning_summary}</p>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {msg.plan.required_analyses.map((a) => (
                        <span key={a} className="rounded bg-teal-50 px-1.5 py-0.5 text-[10px] text-teal-700">
                          {a}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {msg.role === 'assistant' && msg.result?.analysis_id && (
                  <div className="mb-1.5 flex items-center justify-between gap-2">
                    <span className="font-mono text-[9px] text-slate-400">
                      {msg.result.analysis_id}
                    </span>
                    <a
                      href={apiClient.getPdfReportUrl(msg.result.analysis_id)}
                      target="_blank"
                      rel="noreferrer"
                      download={`geoai-report-${msg.result.analysis_id}.pdf`}
                      title="Export response as PDF"
                      aria-label="Export response as PDF"
                      className="inline-flex items-center justify-center rounded-md p-1 text-slate-500 transition hover:bg-slate-200/80 hover:text-teal-700"
                    >
                      <FileDown className="h-3.5 w-3.5" />
                    </a>
                  </div>
                )}

                <FormattedResponse text={msg.text} isUser={msg.role === 'user'} />
                {!msg.ragCached && msg.result?.metrics && (
                  <GeneralVisualSummary metrics={msg.result.metrics} />
                )}
                {!msg.ragCached && Boolean((msg.result?.metrics as Record<string, unknown> | undefined)?.landslide_susceptibility) && (
                  <LandslideVisualSummary
                    ls={(msg.result!.metrics as Record<string, unknown>).landslide_susceptibility as LandslideMetricsView}
                  />
                )}
              </div>
            ))}

            {/* Running Job Progress */}
            {activeJob && activeJob.status !== 'completed' && (
              <div className="rounded-xl border border-sky-200 bg-sky-50/70 p-3 text-xs">
                <div className="flex items-center justify-between font-semibold text-sky-900">
                  <span className="flex items-center gap-1.5">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    {activeJob.current_stage}
                  </span>
                  <span>{activeJob.progress_pct}%</span>
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-sky-100">
                  <div
                    className="h-full bg-sky-600 transition-all duration-300"
                    style={{ width: `${activeJob.progress_pct}%` }}
                  />
                </div>
                <div className="mt-2.5 space-y-1">
                  {activeJob.stages.map((st) => (
                    <div key={st.name} className="flex items-center justify-between text-[11px] text-slate-700">
                      <span className="flex items-center gap-1.5">
                        {st.status === 'completed' ? (
                          <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                        ) : st.status === 'running' ? (
                          <Loader2 className="h-3 w-3 animate-spin text-sky-600" />
                        ) : st.status === 'failed' ? (
                          <AlertTriangle className="h-3 w-3 text-amber-600" />
                        ) : (
                          <span className="h-2 w-2 rounded-full bg-slate-300" />
                        )}
                        {st.name}
                      </span>
                      <span className="text-[10px] capitalize text-slate-500">{st.status}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {activeTab === 'report' && (
          <div className="space-y-3 text-xs">
            {!latestResult ? (
              <p className="text-slate-500">Run an analysis to view the structured report.</p>
            ) : (
              <>
                <GeneralVisualSummary metrics={latestResult.metrics} />
                {Boolean((latestResult.metrics as Record<string, unknown>)?.landslide_susceptibility) && (
                  <LandslideVisualSummary
                    ls={(latestResult.metrics as Record<string, unknown>).landslide_susceptibility as LandslideMetricsView}
                  />
                )}
                {latestResult.composite_assessment && (
                  <div className="rounded-xl border border-teal-200 bg-teal-50/50 p-3">
                    <div className="flex items-center justify-between">
                      <h3 className="font-semibold text-teal-900">
                        {latestResult.composite_assessment.title}
                      </h3>
                      <span className="text-base font-bold text-teal-800">
                        {latestResult.composite_assessment.overall_score ?? 'N/A'}/100
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-600">
                      {latestResult.composite_assessment.confidence_note}
                    </p>
                    <div className="mt-2 space-y-1">
                      {latestResult.composite_assessment.components.map((c) => (
                        <div key={c.factor} className="flex items-center justify-between text-[11px]">
                          <span className="text-slate-700">
                            {c.factor} ({Math.round(c.weight * 100)}%)
                          </span>
                          <span className="font-medium text-slate-900">
                            {c.available ? `${c.normalized_score}/100` : 'Missing'}
                          </span>
                        </div>
                      ))}
                    </div>
                    <p className="mt-2 border-t border-teal-100 pt-1.5 text-[10px] text-slate-500">
                      {latestResult.composite_assessment.disclaimer}
                    </p>
                  </div>
                )}

                {Object.entries(latestResult.structured_report).map(([section, data]) => (
                  <div key={section} className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
                    <h4 className="mb-1.5 font-semibold capitalize text-slate-800">
                      {section.replace(/_/g, ' ')}
                    </h4>
                    <pre className="overflow-x-auto whitespace-pre-wrap text-[11px] text-slate-700">
                      {JSON.stringify(data, null, 2)}
                    </pre>
                  </div>
                ))}

                <div className="flex flex-wrap gap-2 pt-1">
                  <a
                    href={apiClient.getPdfReportUrl(latestResult.analysis_id)}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center gap-1.5 rounded-lg bg-teal-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-teal-800"
                  >
                    <FileDown className="h-3.5 w-3.5" />
                    Download PDF Report
                  </a>
                  <button
                    onClick={handleSaveToNeonStorage}
                    className="flex items-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-3 py-1.5 text-xs font-medium text-teal-800 hover:bg-teal-100"
                  >
                    Save to Neon S3
                  </button>
                  <button
                    onClick={handleN8n}
                    className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <Webhook className="h-3.5 w-3.5" />
                    Send via n8n
                  </button>
                </div>
                {storageStatus && (
                  <p className="text-[11px] text-teal-800">
                    {storageStatus.text}{' '}
                    {storageStatus.url && (
                      <a href={storageStatus.url} target="_blank" rel="noreferrer" className="underline">
                        Open Presigned URL
                      </a>
                    )}
                  </p>
                )}
                {n8nStatus && <p className="text-[11px] text-slate-600">{n8nStatus}</p>}
              </>
            )}
          </div>
        )}

        {activeTab === 'sources' && (
          <div className="space-y-2.5 text-xs">
            {!latestResult ? (
              <p className="text-slate-500">Data provenance appears here after an analysis.</p>
            ) : (
              latestResult.provenance.map((p, idx) => (
                <div key={idx} className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-800">{p.source}</span>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                        p.mode === 'LIVE' ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'
                      }`}
                    >
                      {p.mode}
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-slate-600">
                    <b>Period:</b> {p.observation_period}
                  </p>
                  <p className="text-[11px] text-slate-600">
                    <b>Method:</b> {p.method}
                  </p>
                  <p className="mt-1 text-[11px] text-amber-800">
                    <b>Limitation:</b> {p.confidence_or_limitation}
                  </p>
                </div>
              ))
            )}
          </div>
        )}
      </div>

      {/* Chat Input with Attached Region & CRS Chip */}
      <form onSubmit={handleSubmit} className="space-y-2 border-t border-slate-100 p-3">
        {attachedRegion ? (
          <div className="flex items-center justify-between gap-2 rounded-lg border border-teal-200 bg-teal-50/80 px-2.5 py-1.5 text-[11px]">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 font-semibold text-teal-900">
                <MapPin className="h-3 w-3 shrink-0 text-teal-700" />
                <span className="truncate">{attachedRegion.title}</span>
                <span className="rounded bg-white px-1 py-0.5 text-[10px] font-medium text-teal-800">
                  {attachedRegion.area}
                </span>
              </div>
              <p className="truncate font-mono text-[10px] text-teal-700">
                {attachedRegion.coords} • EPSG:4326 → {attachedRegion.crs}
              </p>
            </div>
            <button
              type="button"
              onClick={onClearSelection}
              title="Detach selected region"
              className="rounded p-0.5 text-teal-700 hover:bg-teal-100"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ) : latestResult ? (
          <div className="rounded-lg border border-sky-200 bg-sky-50/80 px-2.5 py-1.5 text-[11px] text-sky-900">
            Session RAG active (<b>{conversationId}</b>) — ask follow-up questions without re-selecting a region.
          </div>
        ) : (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[11px] text-slate-500">
            No region attached — draw a box/polygon or click a point on the map.
          </div>
        )}

        <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 focus-within:border-teal-600 focus-within:bg-white">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              selection
                ? 'Ask about this selected area...'
                : latestResult
                  ? 'Ask a follow-up from this session analysis...'
                  : 'Select a location on the map first...'
            }
            disabled={!canChat || isRunning}
            className="w-full bg-transparent text-xs text-slate-800 outline-none placeholder:text-slate-400 disabled:cursor-not-allowed"
          />
          <button
            type="submit"
            disabled={!canChat || !input.trim() || isRunning}
            className="rounded-lg bg-teal-700 p-1.5 text-white transition hover:bg-teal-800 disabled:bg-slate-300"
          >
            {isRunning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
          </button>
        </div>
      </form>
    </aside>
  )
}
