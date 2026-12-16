import type { AnalysisResult } from '../app/page'

const delays = [15, 30, 60, 120, 300]
const limit = 30 * 60 * 1000

function sleep(ms: number, signal: AbortSignal) {
  return new Promise<void>(resolve => {
    function done() {
      clearTimeout(timer)
      signal.removeEventListener('abort', done)
      resolve()
    }
    const timer = setTimeout(done, ms)
    signal.addEventListener('abort', done, { once: true })
  })
}

// Only an explicit 202 permits another request. The same deadline covers
// pauses, network time, and the final request.
export async function waitForProfile(
  username: string,
  stop: AbortSignal,
  onPending: () => void,
  available = () => navigator.onLine !== false && !document.hidden,
): Promise<AnalysisResult | null> {
  const deadline = Date.now() + limit
  const controller = new AbortController()
  const abort = () => controller.abort()
  stop.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(abort, limit)
  const active = () => !stop.aborted && !controller.signal.aborted && Date.now() < deadline
  let attempt = 0
  try {
    while (active()) {
      if (!available()) {
        onPending()
        await sleep(15000, controller.signal)
        continue
      }
      const response = await fetch('/api/profile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, resume: true }),
        signal: controller.signal,
      })
      if (!active()) break
      if (response.status === 202) {
        onPending()
        await sleep(delays[Math.min(attempt++, delays.length - 1)] * 1000, controller.signal)
        continue
      }
      if (response.status !== 200) break
      const data = await response.json()
      if (active() && data?.username === username && data.data_source === 'full_scrape'
        && data.is_partial_data === false && !data.stale && Number.isInteger(data.total_films)
        && data.total_films > 0 && (data.obscurity_score === null || Number.isFinite(data.obscurity_score))) {
        return data
      }
      break
    }
  } catch {
    // A failed request ends this opt-in session. The visitor can retry manually.
  } finally {
    clearTimeout(timer)
    stop.removeEventListener('abort', abort)
  }
  return null
}
