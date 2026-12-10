import { useCallback, useEffect, useRef, useState } from 'react'
import { apiClient } from './api/client'
import { AssistantPanel } from './components/AssistantPanel'
import { MapWorkspace } from './components/MapWorkspace'
import { RealtimeJobsSync } from './components/RealtimeJobsSync'
import { SidebarLeft } from './components/SidebarLeft'
import type {
  AnalysisResult,
  AppMode,
  ChatMessage,
  ChennaiPreset,
  GeometrySelection,
  HealthResponse,
  JobStatusResponse,
  MapOverlayLayer,
  RecentJobItem,
} from './types/geoai'

const newConversationId = () => `chat_${Math.random().toString(36).slice(2, 12)}`

const sortJobsNewest = (items: RecentJobItem[]): RecentJobItem[] =>
  [...items].sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())

export default function App() {
  const [leftCollapsed, setLeftCollapsed] = useState(false)
  const [rightCollapsed, setRightCollapsed] = useState(false)

  const [conversationId, setConversationId] = useState<string>(newConversationId)
  const [focusNonce, setFocusNonce] = useState(0)
  const [appMode, setAppMode] = useState<AppMode>('auto')
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [presets, setPresets] = useState<ChennaiPreset[]>([])
  const [regionScopeFootnote, setRegionScopeFootnote] = useState<string>(
    'Region selection is focused on 5 pre-cached Indian target regions (Overture Maps ODbL + Microsoft ML Buildings CDLA-Permissive-2.0) in local & Neon DB storage. Esri & OSM tiles are visual-only.',
  )
  const [recentJobs, setRecentJobs] = useState<RecentJobItem[]>([])
  const deletedJobIdsRef = useRef<Set<string>>(new Set())

  const [selection, setSelection] = useState<GeometrySelection | null>(null)
  const [comparisonSelection, setComparisonSelection] = useState<GeometrySelection | null>(null)
  const [overlays, setOverlays] = useState<MapOverlayLayer[]>([])
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [activeJob, setActiveJob] = useState<JobStatusResponse | null>(null)
  const [latestResult, setLatestResult] = useState<AnalysisResult | null>(null)
  const [isRunning, setIsRunning] = useState(false)

  const refreshLists = async () => {
    try {
      const [h, lp, rec] = await Promise.all([
        apiClient.getHealth(),
        apiClient.getLayersAndPresets(),
        apiClient.getRecentAnalyses(),
      ])
      setHealth(h)
      setPresets(lp.regions ?? lp.presets)
      if (lp.region_scope_footnote) {
        setRegionScopeFootnote(lp.region_scope_footnote)
      }
      setRecentJobs(sortJobsNewest(rec.items.filter((j) => !deletedJobIdsRef.current.has(j.job_id))))
    } catch {
      // Backend may still be booting
    }
  }

  const handleLiveJobs = useCallback((items: RecentJobItem[]) => {
    setRecentJobs(sortJobsNewest(items.filter((j) => !deletedJobIdsRef.current.has(j.job_id))))
  }, [])

  useEffect(() => {
    refreshLists()
  }, [])

  const handleSendQuestion = async (question: string, regionBadge?: string) => {
    if (!selection && !latestResult) return
    const historyPayload = messages.slice(-8).map((m) => ({
      role: m.role,
      text: m.text.slice(0, 700),
    }))
    const userMsg: ChatMessage = {
      id: `u_${Date.now()}`,
      role: 'user',
      text: question,
      regionBadge,
      timestamp: new Date().toISOString(),
    }
    setMessages((prev) => [...prev, userMsg])
    setIsRunning(true)
    setActiveJob({
      job_id: 'pending',
      status: 'running',
      progress_pct: 15,
      current_stage: selection
        ? 'Planning spatial query & inspecting context...'
        : `Reading Spatial RAG memory (${conversationId}) & synthesizing...`,
      stages: [
        { name: 'Session Context & Spatial RAG Lookup', status: 'running', detail: `Session ${conversationId}` },
        {
          name: 'Vector & Satellite GeoAI Execution',
          status: selection ? 'pending' : 'skipped',
          detail: selection ? 'Pending planner' : 'Checking if existing evidence covers follow-up',
        },
        { name: 'Evidence-Cited Synthesis', status: 'pending', detail: '' },
      ],
      result: null,
      error: null,
    })

    try {
      const start = await apiClient.startChatJob(
        question,
        selection,
        appMode,
        comparisonSelection,
        historyPayload,
        conversationId,
        latestResult?.analysis_id,
      )
      if (start.conversation_id) {
        setConversationId(start.conversation_id)
      }
      if (!start.async && start.result) {
        setLatestResult(start.result)
        setActiveJob(null)
        setMessages((prev) => [
          ...prev,
          {
            id: `a_${Date.now()}`,
            role: 'assistant',
            text: start.result!.explanation,
            ragCached: Boolean(start.rag_cached),
            plan: start.result!.plan,
            result: start.result!,
            timestamp: new Date().toISOString(),
          },
        ])
        refreshLists()
        return
      }
      const jobId = start.job_id
      setActiveJob({
        job_id: jobId,
        status: 'queued',
        progress_pct: 10,
        current_stage: start.acknowledgement || 'Starting spatial analysis...',
        stages: [],
        result: null,
        error: null,
      })

      // Poll async job until completed or failed
      let done = false
      while (!done) {
        await new Promise((r) => setTimeout(r, 700))
        const status = await apiClient.pollJob(jobId)
        setActiveJob(status)

        if (status.status === 'completed' && status.result) {
          done = true
          setLatestResult(status.result)
          setOverlays(status.result.overlays)
          setMessages((prev) => [
            ...prev,
            {
              id: `a_${Date.now()}`,
              role: 'assistant',
              text: status.result!.explanation,
              plan: status.result!.plan,
              result: status.result!,
              timestamp: new Date().toISOString(),
            },
          ])
          refreshLists()
        } else if (status.status === 'failed') {
          done = true
          setMessages((prev) => [
            ...prev,
            {
              id: `err_${Date.now()}`,
              role: 'assistant',
              text: `Analysis failed: ${status.error || 'Unknown error'}`,
              timestamp: new Date().toISOString(),
            },
          ])
        }
      }
    } catch (err) {
      setActiveJob(null)
      setMessages((prev) => [
        ...prev,
        {
          id: `err_${Date.now()}`,
          role: 'assistant',
          text: `Unable to reach GeoAI backend: ${err instanceof Error ? err.message : 'Request failed'}`,
          timestamp: new Date().toISOString(),
        },
      ])
    } finally {
      setIsRunning(false)
    }
  }

  const handleToggleOverlay = (layerId: string) => {
    setOverlays((prev) => prev.map((l) => (l.id === layerId ? { ...l, visible: !l.visible } : l)))
  }

  const handleSelectRecentJob = async (jobId: string) => {
    try {
      const job = await apiClient.pollJob(jobId)
      if (!job.result) return
      const res = job.result
      setLatestResult(res)
      setOverlays(res.overlays || [])
      if (res.selection) {
        setSelection(res.selection)
      }
      const restoredCid = job.session?.conversation_id || res.conversation_id
      if (restoredCid) {
        setConversationId(restoredCid)
      }
      setFocusNonce((n) => n + 1)

      let restoredMsgs: ChatMessage[] | null = null
      if (job.session?.messages && job.session.messages.length > 0) {
        const msgs = job.session.messages
        restoredMsgs = msgs.map((m, idx) => ({
          id: `restored_${jobId}_${idx}`,
          role: m.role,
          text: m.text,
          plan: idx === msgs.length - 1 ? res.plan : undefined,
          result: idx === msgs.length - 1 ? res : undefined,
          timestamp: res.created_at,
        }))
      } else if (restoredCid) {
        try {
          const sess = await apiClient.getConversationSession(restoredCid)
          if (sess.messages && sess.messages.length > 0) {
            restoredMsgs = sess.messages.map((m, idx) => ({
              id: `restored_${jobId}_${idx}`,
              role: m.role,
              text: m.text,
              plan: idx === sess.messages.length - 1 ? res.plan : undefined,
              result: idx === sess.messages.length - 1 ? res : undefined,
              timestamp: res.created_at,
            }))
          }
        } catch {
          // Session not persisted yet; fall back cleanly
        }
      }
      if (!restoredMsgs) {
        restoredMsgs = [
          {
            id: `u_hist_${jobId}`,
            role: 'user',
            text: res.question,
            timestamp: res.created_at,
          },
          {
            id: `a_hist_${jobId}`,
            role: 'assistant',
            text: res.explanation,
            plan: res.plan,
            result: res,
            timestamp: res.created_at,
          },
        ]
      }
      setMessages(restoredMsgs)
    } catch {
      // Ignore missing job
    }
  }

  const handleDeleteRecentJob = async (jobId: string) => {
    deletedJobIdsRef.current.add(jobId)
    setRecentJobs((prev) => prev.filter((j) => j.job_id !== jobId))
    if (latestResult?.analysis_id === jobId) {
      handleNewAnalysis()
      setSelection(null)
    }
    try {
      await apiClient.deleteAnalysisJob(jobId)
      await refreshLists()
    } catch {
      // Keep UI updated; retry list sync cleanly
    }
  }

  const handleRenameRecentJob = async (jobId: string, title: string) => {
    setRecentJobs((prev) => prev.map((j) => (j.job_id === jobId ? { ...j, title } : j)))
    try {
      await apiClient.renameAnalysisJob(jobId, title)
    } catch {
      await refreshLists()
    }
  }

  const handleNewAnalysis = () => {
    setConversationId(newConversationId())
    setMessages([])
    setActiveJob(null)
    setLatestResult(null)
    setOverlays([])
  }

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-slate-50">
      <RealtimeJobsSync onLiveJobs={handleLiveJobs} />
      <SidebarLeft
        collapsed={leftCollapsed}
        onToggleCollapse={() => setLeftCollapsed((v) => !v)}
        onNewAnalysis={handleNewAnalysis}
        recentJobs={recentJobs}
        onSelectRecentJob={handleSelectRecentJob}
        onRenameRecentJob={handleRenameRecentJob}
        onDeleteRecentJob={handleDeleteRecentJob}
        overlays={overlays}
        onToggleOverlay={handleToggleOverlay}
        appMode={appMode}
        onChangeMode={setAppMode}
        health={health}
      />

      <main className="relative flex-1 overflow-hidden">
        <MapWorkspace
          selection={selection}
          onSelectionChange={setSelection}
          comparisonSelection={comparisonSelection}
          onComparisonChange={setComparisonSelection}
          overlays={overlays}
          presets={presets}
          regionScopeFootnote={regionScopeFootnote}
          focusNonce={focusNonce}
        />
      </main>

      <AssistantPanel
        collapsed={rightCollapsed}
        onToggleCollapse={() => setRightCollapsed((v) => !v)}
        conversationId={conversationId}
        selection={selection}
        onClearSelection={() => setSelection(null)}
        messages={messages}
        activeJob={activeJob}
        latestResult={latestResult}
        isRunning={isRunning}
        onSendQuestion={handleSendQuestion}
      />
    </div>
  )
}
