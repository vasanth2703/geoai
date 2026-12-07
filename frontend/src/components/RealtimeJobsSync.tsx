import { useCallback, useEffect, useState } from 'react'
import type { SealedLiveQuery } from '@neon/realtime/client'
import { useLiveQuery } from '@neon/realtime-react'
import { apiClient } from '../api/client'
import { realtimeClient } from '../lib/neonClient'
import type { RecentJobItem } from '../types/geoai'

interface RealtimeJobsSyncProps {
  onLiveJobs: (items: RecentJobItem[]) => void
}

export function RealtimeJobsSync({ onLiveJobs }: RealtimeJobsSyncProps) {
  const [sealed, setSealed] = useState<SealedLiveQuery<RecentJobItem> | null>(null)

  const fetchSealed = useCallback(async () => {
    const res = await apiClient.sealRealtimeJobsQuery()
    return res as unknown as SealedLiveQuery<RecentJobItem>
  }, [])

  useEffect(() => {
    if (!realtimeClient) return
    let active = true
    fetchSealed()
      .then((q) => {
        if (active && q && typeof q === 'object' && 'token' in q) {
          setSealed(q)
        }
      })
      .catch(() => {
        // Realtime falls back cleanly to REST polling when unreachable
      })
    return () => {
      active = false
    }
  }, [fetchSealed])

  if (!realtimeClient || !sealed) return null
  return <LiveJobsSubscriber sealedQuery={sealed} refreshQuery={fetchSealed} onLiveJobs={onLiveJobs} />
}

function LiveJobsSubscriber({
  sealedQuery,
  refreshQuery,
  onLiveJobs,
}: {
  sealedQuery: SealedLiveQuery<RecentJobItem>
  refreshQuery: () => Promise<SealedLiveQuery<RecentJobItem>>
  onLiveJobs: (items: RecentJobItem[]) => void
}) {
  const { data } = useLiveQuery(sealedQuery, { refreshQuery })

  useEffect(() => {
    if (data && data.length > 0) {
      onLiveJobs([...data])
    }
  }, [data, onLiveJobs])

  return null
}
