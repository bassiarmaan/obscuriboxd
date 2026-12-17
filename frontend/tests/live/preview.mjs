// Production UI smoke test. Only same-origin page/assets are fetched.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { chromium } from 'playwright-core'

const base = new URL(process.argv[2] || 'https://www.obscuriboxd.com')
const chrome = process.env.CHROME_BIN || 'google-chrome'
const browser = await chromium.launch({
  executablePath: chrome.includes('/') ? chrome : execFileSync('which', [chrome], { encoding: 'utf8' }).trim(),
})
const username = 'preview_fixture'
const requests = [], errors = []
try {
  const page = await browser.newPage({ serviceWorkers: 'block', viewport: { width: 375, height: 839 } })
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/*', route => {
    const req = route.request()
    const url = new URL(req.url())
    if (url.origin !== base.origin) return route.abort()
    if (url.pathname !== '/api/profile') return req.method() === 'GET' ? route.continue() : route.abort()
    if (req.method() !== 'POST') return route.abort()
    const body = req.postDataJSON()
    requests.push(body)
    const full = body.refresh === true
    const count = full ? 74 : 2
    return route.fulfill({ json: {
      username, total_films: count, watch_count_coverage: count, average_rating: 4,
      data_source: full ? 'full_scrape' : 'rss_fallback', is_partial_data: !full,
      obscurity_score: full ? 63 : null, score_range: null,
      top_genres: { Drama: count }, decade_breakdown: { '1990s': count },
      country_breakdown: { USA: count }, rating_distribution: { '4.0': count },
      director_counts: {}, mood_analysis: {}, films_by_decade: {},
      most_obscure_films: [], most_mainstream_films: [],
    } })
  })

  await page.goto(base.href, { waitUntil: 'load' })
  await page.getByPlaceholder('username', { exact: true }).fill(username)
  await page.getByRole('button', { name: 'GO', exact: true }).click()
  const preview = page.getByRole('heading', { name: 'Recent films preview' })
  const retry = page.getByRole('button', { name: 'Retry full profile' })
  const score = page.getByText('obscurity', { exact: true })
  await preview.waitFor()
  assert.equal(await score.count(), 0)
  assert.equal(await retry.isEnabled(), true)

  await retry.click()
  await score.waitFor()
  await page.getByText('@' + username, { exact: true }).waitFor()
  await page.getByText('63', { exact: true }).waitFor()
  await page.getByText(/watch counts for 74 of 74/).waitFor()
  assert.equal(await preview.count(), 0)
  assert.equal(await retry.count(), 0)
  assert.deepEqual(requests, [{ username, refresh: false }, { username, refresh: true }])
  assert.deepEqual(errors, [])
  console.log('Mocked recent-only preview withheld the score. Retry displayed a full result.')
} finally {
  await browser.close()
}
