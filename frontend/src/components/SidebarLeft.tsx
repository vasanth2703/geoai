import { useState } from 'react'
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  Compass,
  Database,
  Layers,
  Pencil,
  Plus,
  Settings,
  Trash2,
  X,
} from 'lucide-react'
import { AuthBar } from './AuthBar'
import type {
  AppMode,
  HealthResponse,
  MapOverlayLayer,
  RecentJobItem,
} from '../types/geoai'

interface SidebarLeftProps {
  collapsed: boolean
  onToggleCollapse: () => void
  onNewAnalysis: () => void
  recentJobs: RecentJobItem[]
  onSelectRecentJob: (jobId: string) => void
  onRenameRecentJob: (jobId: string, title: string) => void
  onDeleteRecentJob: (jobId: string) => void
  overlays: MapOverlayLayer[]
  onToggleOverlay: (layerId: string) => void
  appMode: AppMode
  onChangeMode: (mode: AppMode) => void
  health: HealthResponse | null
}

export function SidebarLeft({
  collapsed,
  onToggleCollapse,
  onNewAnalysis,
  recentJobs,
  onSelectRecentJob,
  onRenameRecentJob,
  onDeleteRecentJob,
  overlays,
  onToggleOverlay,
  appMode,
  onChangeMode,
  health,
}: SidebarLeftProps) {
  const [editingJobId, setEditingJobId] = useState<string | null>(null)
  const [draftTitle, setDraftTitle] = useState('')
  if (collapsed) {
    return (
      <aside className="flex h-full w-12 flex-col items-center border-r border-slate-200 bg-white py-3">
        <button
          onClick={onToggleCollapse}
          className="rounded-lg p-2 text-slate-600 hover:bg-slate-100"
          title="Expand sidebar"
        >
          <ChevronRight className="h-4 w-4" />
        </button>
        <div className="mt-4 flex flex-col gap-3 text-slate-500">
          <button onClick={onNewAnalysis} title="New Analysis" className="rounded-lg p-2 hover:bg-teal-50 hover:text-teal-700">
            <Plus className="h-4 w-4" />
          </button>
          <Layers className="mx-auto h-4 w-4" />
          <Clock className="mx-auto h-4 w-4" />
        </div>
      </aside>
    )
  }

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col border-r border-slate-200 bg-white">
      {/* Header / Brand */}
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal-700 text-white shadow-sm">
            <Compass className="h-4 w-4" />
          </div>
          <div>
            <h1 className="text-sm font-semibold tracking-tight text-slate-900">GeoAI</h1>
            <p className="text-[11px] text-slate-500">Spatial Intelligence</p>
          </div>
        </div>
        <button
          onClick={onToggleCollapse}
          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
          title="Collapse sidebar"
        >
          <ChevronLeft className="h-4 w-4" />
        </button>
      </div>

      {/* New Analysis CTA */}
      <div className="p-3">
        <button
          onClick={onNewAnalysis}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-teal-700 px-3 py-2 text-xs font-medium text-white shadow-sm transition hover:bg-teal-800"
        >
          <Plus className="h-4 w-4" />
          New Spatial Analysis
        </button>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto px-3 pb-4">
        {/* Data Layers */}
        <section>
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            <Layers className="h-3.5 w-3.5" />
            <span>Analytical Layers</span>
          </div>
          {overlays.length === 0 ? (
            <p className="rounded-lg bg-slate-50 px-2.5 py-2 text-xs text-slate-500">
              Run an analysis to generate map overlays.
            </p>
          ) : (
            <div className="space-y-1.5">
              {overlays.map((layer) => (
                <label
                  key={layer.id}
                  className="flex cursor-pointer items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-2.5 py-1.5 text-xs hover:bg-slate-100"
                >
                  <span className="flex items-center gap-2 truncate pr-2">
                    <span
                      className="h-2.5 w-2.5 shrink-0 rounded-full"
                      style={{ backgroundColor: layer.color }}
                    />
                    <span className="truncate text-slate-700" title={layer.name}>
                      {layer.name}
                    </span>
                  </span>
                  <input
                    type="checkbox"
                    checked={layer.visible}
                    onChange={() => onToggleOverlay(layer.id)}
                    className="h-3.5 w-3.5 rounded accent-teal-700"
                  />
                </label>
              ))}
            </div>
          )}
        </section>

        {/* Recent Analyses */}
        <section>
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            <Clock className="h-3.5 w-3.5" />
            <span>Recent Analyses</span>
          </div>
          {recentJobs.length === 0 ? (
            <p className="rounded-lg bg-slate-50 px-2.5 py-2 text-xs text-slate-500">
              No previous runs yet.
            </p>
          ) : (
            <div className="space-y-1">
              {recentJobs.slice(0, 12).map((job) => {
                const displayTitle = job.title || job.question
                const isEditing = editingJobId === job.job_id
                return (
                  <div
                    key={job.job_id}
                    onClick={() => {
                      if (!isEditing) onSelectRecentJob(job.job_id)
                    }}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (!isEditing && (e.key === 'Enter' || e.key === ' ')) onSelectRecentJob(job.job_id)
                    }}
                    className="group flex w-full cursor-pointer items-center justify-between gap-1 rounded-lg border border-transparent px-2.5 py-1.5 text-left transition hover:border-slate-200 hover:bg-slate-50"
                  >
                    <div className="min-w-0 flex-1">
                      {isEditing ? (
                        <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                          <input
                            value={draftTitle}
                            onChange={(e) => setDraftTitle(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' && draftTitle.trim()) {
                                onRenameRecentJob(job.job_id, draftTitle.trim())
                                setEditingJobId(null)
                              } else if (e.key === 'Escape') {
                                setEditingJobId(null)
                              }
                            }}
                            autoFocus
                            className="w-full rounded border border-teal-300 bg-white px-1.5 py-0.5 text-xs text-slate-800 outline-none"
                          />
                          <button
                            type="button"
                            onClick={() => {
                              if (draftTitle.trim()) onRenameRecentJob(job.job_id, draftTitle.trim())
                              setEditingJobId(null)
                            }}
                            className="rounded p-0.5 text-emerald-700 hover:bg-emerald-50"
                            title="Save title"
                          >
                            <Check className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingJobId(null)}
                            className="rounded p-0.5 text-slate-500 hover:bg-slate-100"
                            title="Cancel"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ) : (
                        <>
                          <p className="truncate text-xs font-medium text-slate-800" title={displayTitle}>
                            {displayTitle}
                          </p>
                          <p className="mt-0.5 text-[10px] text-slate-500">
                            {job.status} • {job.progress_pct}%
                          </p>
                        </>
                      )}
                    </div>
                    {!isEditing && (
                      <div className="flex shrink-0 items-center gap-0.5">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            setEditingJobId(job.job_id)
                            setDraftTitle(displayTitle)
                          }}
                          title="Rename chat"
                          className="rounded p-1 text-slate-400 opacity-70 transition hover:bg-slate-200/70 hover:text-teal-700 group-hover:opacity-100"
                        >
                          <Pencil className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            onDeleteRecentJob(job.job_id)
                          }}
                          title="Delete analysis"
                          className="rounded p-1 text-slate-400 opacity-70 transition hover:bg-rose-50 hover:text-rose-600 group-hover:opacity-100"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </section>

        {/* Settings / Data Mode */}
        <section className="border-t border-slate-100 pt-3">
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            <Settings className="h-3.5 w-3.5" />
            <span>Data Mode & Services</span>
          </div>
          <div className="grid grid-cols-3 gap-1 rounded-lg bg-slate-100 p-1 text-[11px]">
            {(['auto', 'live', 'demo'] as AppMode[]).map((m) => (
              <button
                key={m}
                onClick={() => onChangeMode(m)}
                className={`rounded-md py-1 font-medium capitalize transition ${
                  appMode === m ? 'bg-white text-teal-800 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {m}
              </button>
            ))}
          </div>
          <p className="mt-1.5 text-[11px] text-slate-500">
            {appMode === 'demo'
              ? 'Demonstration Mode: uses labelled Chennai sample dataset.'
              : appMode === 'live'
                ? 'Live Mode: queries real OSM Overpass & Planetary Computer STAC.'
                : 'Auto Mode: attempts live APIs; reports unavailable credentials cleanly.'}
          </p>

          <div className="mt-2.5">
            <AuthBar />
          </div>

          {health && (
            <div className="mt-2.5 space-y-1 rounded-lg border border-slate-100 bg-slate-50 p-2 text-[10px]">
              <div className="flex items-center justify-between font-semibold text-slate-700">
                <span className="flex items-center gap-1">
                  <Database className="h-3 w-3" />
                  {health.database_backend}
                </span>
                <span className="text-emerald-700">Online</span>
              </div>
              {Object.entries(health.services).map(([k, v]) => (
                <div key={k} className="flex items-center justify-between text-slate-600" title={v.detail}>
                  <span className="truncate">{k}</span>
                  <span className={v.available ? 'text-emerald-700 font-medium' : 'text-amber-600'}>
                    {v.available ? 'Ready' : 'Fallback'}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </aside>
  )
}
