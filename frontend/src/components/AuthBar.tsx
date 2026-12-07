import { useState } from 'react'
import { LogIn, LogOut, ShieldCheck, UserPlus } from 'lucide-react'
import { authClient } from '../lib/neonClient'

export function AuthBar() {
  if (!authClient) {
    return (
      <div className="rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-2 text-[11px] text-slate-500">
        Neon Auth URL not configured.
      </div>
    )
  }

  return <NeonAuthSessionPanel client={authClient} />
}

function NeonAuthSessionPanel({ client }: { client: NonNullable<typeof authClient> }) {
  const sessionState = client.useSession()
  const user = sessionState.data?.user
  const [expanded, setExpanded] = useState(false)
  const [mode, setMode] = useState<'signin' | 'signup'>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [pending, setPending] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setPending(true)
    setErrorMsg(null)
    try {
      if (mode === 'signup') {
        const res = await client.signUp.email({ email, password, name: name || email.split('@')[0] })
        if (res.error) setErrorMsg(res.error.message || 'Sign-up failed')
      } else {
        const res = await client.signIn.email({ email, password })
        if (res.error) setErrorMsg(res.error.message || 'Sign-in failed')
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Authentication request failed')
    } finally {
      setPending(false)
    }
  }

  const handleSignOut = async () => {
    setPending(true)
    try {
      await client.signOut()
    } finally {
      setPending(false)
    }
  }

  if (sessionState.isPending) {
    return <p className="text-[11px] text-slate-500">Checking Neon Auth session...</p>
  }

  if (user) {
    return (
      <div className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/70 px-2.5 py-2 text-xs">
        <div className="min-w-0">
          <p className="flex items-center gap-1 font-semibold text-emerald-900">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{user.name || user.email}</span>
          </p>
          <p className="truncate text-[10px] text-emerald-700">{user.email}</p>
        </div>
        <button
          onClick={handleSignOut}
          disabled={pending}
          className="ml-2 rounded-md p-1 text-emerald-800 hover:bg-emerald-100"
          title="Sign out"
        >
          <LogOut className="h-3.5 w-3.5" />
        </button>
      </div>
    )
  }

  if (!expanded) {
    return (
      <div className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-1.5 text-[11px] text-slate-600">
        <span>Guest mode (no login needed)</span>
        <button
          type="button"
          onClick={() => setExpanded(true)}
          className="font-medium text-teal-700 hover:underline"
        >
          Sign in
        </button>
      </div>
    )
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-1.5 rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 text-[11px]">
      <div className="flex items-center justify-between">
        <span className="font-semibold text-slate-700">Optional Sign-In</span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setMode((m) => (m === 'signin' ? 'signup' : 'signin'))
              setErrorMsg(null)
            }}
            className="text-teal-700 hover:underline"
          >
            {mode === 'signin' ? 'Create account' : 'Have account?'}
          </button>
          <button
            type="button"
            onClick={() => setExpanded(false)}
            className="text-slate-400 hover:text-slate-600"
          >
            Hide
          </button>
        </div>
      </div>
      {mode === 'signup' && (
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Name"
          className="w-full rounded border border-slate-200 bg-white px-2 py-1 text-[11px] outline-none focus:border-teal-600"
        />
      )}
      <input
        type="email"
        required
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        placeholder="Email"
        className="w-full rounded border border-slate-200 bg-white px-2 py-1 text-[11px] outline-none focus:border-teal-600"
      />
      <input
        type="password"
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        placeholder="Password"
        className="w-full rounded border border-slate-200 bg-white px-2 py-1 text-[11px] outline-none focus:border-teal-600"
      />
      {errorMsg && <p className="text-[10px] text-rose-600">{errorMsg}</p>}
      <button
        type="submit"
        disabled={pending}
        className="flex w-full items-center justify-center gap-1.5 rounded bg-teal-700 py-1 font-medium text-white hover:bg-teal-800 disabled:opacity-50"
      >
        {mode === 'signin' ? <LogIn className="h-3 w-3" /> : <UserPlus className="h-3 w-3" />}
        {pending ? 'Working...' : mode === 'signin' ? 'Sign In' : 'Sign Up'}
      </button>
    </form>
  )
}
