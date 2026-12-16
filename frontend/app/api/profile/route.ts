import { getCache } from '@vercel/functions'
import { lookup } from '@/lib/profile-cache'
import { normalizeUsername } from '@/lib/username'

export const maxDuration = 120
const headers = { 'Cache-Control': 'private, no-store' }

export async function POST(request: Request) {
  if (!request.headers.get('content-type')?.startsWith('application/json') ||
      Number(request.headers.get('content-length')) > 1024) {
    return Response.json({ detail: 'Expected a username.' }, { status: 400, headers })
  }
  const input = await request.json().catch(() => null)
  const username = typeof input?.username === 'string' && normalizeUsername(input.username)
  if (!username) return Response.json({ detail: 'Invalid username.' }, { status: 400, headers })

  let cache
  try {
    cache = getCache({ namespace: 'obscuriboxd' })
  } catch {
    // A missing runtime cache must not prevent a live lookup.
  }
  const resume = input.resume === true
  const result = await lookup(username, !resume && input.refresh === true, cache, async () => {
    const origin = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000'
    const response = await fetch(origin + '/analyze', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(110000),
      body: JSON.stringify({ username, resume }),
    })
    if (response.status === 202 && resume) {
      return { status: 202, body: { detail: 'Waiting for a full profile.' } }
    }
    if (response.status === 403 || response.status === 404) {
      const error = await response.json().catch(() => null)
      return { status: response.status, body: {
        detail: typeof error?.detail === 'string' ? error.detail : 'Profile unavailable.',
      } }
    }
    const body = await response.json()
    if (response.ok && (body?.username !== username || !Number.isInteger(body.total_films))) {
      throw new Error('Unexpected result')
    }
    return { status: response.status, body }
  })
  return Response.json(result.body, {
    status: result.status, headers: result.status === 202 ? { ...headers, 'Retry-After': '15' } : headers,
  })
}
