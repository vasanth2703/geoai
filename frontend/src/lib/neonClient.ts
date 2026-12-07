import { createAuthClient } from '@neon/auth'
import { BetterAuthReactAdapter } from '@neon/auth/react/adapters'
import { createRealtimeClient, type RealtimeClient } from '@neon/realtime/client'

const authUrl = import.meta.env.VITE_NEON_AUTH_URL as string | undefined
const realtimeUrl = import.meta.env.VITE_NEON_REALTIME_URL as string | undefined

export const authClient = authUrl
  ? createAuthClient(authUrl, {
      adapter: BetterAuthReactAdapter(),
    })
  : null

export const realtimeClient: RealtimeClient | null = realtimeUrl
  ? createRealtimeClient({
      url: realtimeUrl,
    })
  : null
