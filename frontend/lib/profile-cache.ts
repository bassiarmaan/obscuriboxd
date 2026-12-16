import type { AnalysisResult } from '../app/page'
import type { getCache } from '@vercel/functions'

type Store = Pick<ReturnType<typeof getCache>, 'get' | 'set' | 'delete'>
type Snapshot = { at: number, data: AnalysisResult }
type Lookup = { status: number, body: AnalysisResult | { detail: string } }
const freshMs = 15 * 60 * 1000
const keepSeconds = 24 * 60 * 60

function complete(value: unknown, username: string): value is AnalysisResult {
  const d = value as AnalysisResult | undefined
  return d?.username === username && d.data_source === 'full_scrape' && d.is_partial_data === false
    && Number.isInteger(d.total_films) && d.total_films > 0 && Number.isFinite(d.obscurity_score)
    && Number.isInteger(d.watch_count_coverage) && d.watch_count_coverage > 0
    && d.watch_count_coverage <= d.total_films && Array.isArray(d.most_obscure_films)
    && Array.isArray(d.most_mainstream_films) && !!d.country_breakdown
}

function reuse(snapshot: Snapshot, stale: boolean): Lookup {
  return { status: 200, body: {
    ...snapshot.data, cached_at: new Date(snapshot.at).toISOString(), stale,
  } }
}

// Only a complete result from the fixed Render origin can enter the cache.
// Caller-supplied files, credentials, raw film histories and partial lists never do.
export async function lookup(
  username: string, refresh: boolean, store: Store | undefined, load: () => Promise<Lookup>,
  now = Date.now,
): Promise<Lookup> {
  const key = 'profile-v1:' + username
  const saved = await store?.get(key).catch(() => null) as Snapshot | undefined
  const age = saved ? now() - saved.at : Infinity
  const previous = saved && age >= 0 && age < keepSeconds * 1000 && complete(saved.data, username) ? saved : null
  if (previous && !refresh && age < freshMs) return reuse(previous, false)

  const result = await load().catch(() => ({
    status: 503, body: { detail: 'Profile lookup is temporarily unavailable. You can still import your export.' },
  }))
  if (result.status === 403 || result.status === 404) {
    // Never return an older result after learning the profile is private or gone.
    await store?.delete(key).catch(() => {})
    return result
  }
  if (result.status === 200 && complete(result.body, username)) {
    await store?.set(key, { at: now(), data: result.body }, { ttl: keepSeconds, name: 'Public film summary' }).catch(() => {})
    return result
  }
  // A refreshed full library can legitimately lack measured counts. Never let
  // an old score replace that newer result, even on subsequent lookups.
  if (result.status === 200 && 'username' in result.body && result.body.username === username &&
      result.body.data_source === 'full_scrape' && result.body.is_partial_data === false &&
      result.body.watch_count_coverage === 0) {
    await store?.delete(key).catch(() => {})
    return { status: 200, body: { ...result.body, obscurity_score: null } }
  }
  // A slow refresh can cross the expiry threshold after the cache read.
  if (previous && now() - previous.at < keepSeconds * 1000 &&
      (result.status >= 500 || result.status === 429 || result.status === 200)) {
    return reuse(previous, true)
  }
  // Do not score a preview even if a backend omits or contradicts the partial flag.
  if (result.status === 200 && 'username' in result.body) {
    const data = result.body
    if (data.is_partial_data || data.data_source !== 'full_scrape') {
      return { status: 200, body: {
        ...data, is_partial_data: true, obscurity_score: null, score_range: null,
        data_note: data.data_source === 'rss_fallback'
          ? 'Only recent diary entries were available. We need the full history to calculate a score.'
          : 'Only part of this profile loaded. We need the full history to calculate a score.',
      } }
    }
  }
  return result
}
