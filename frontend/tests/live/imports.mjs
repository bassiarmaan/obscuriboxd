// node tests/live/imports.mjs [origin]  (requires Chrome or CHROME_BIN)
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { gunzipSync } from 'node:zlib'
import { zipSync, strToU8 } from 'fflate'
import { chromium } from 'playwright-core'

const origin = new URL(process.argv[2] || 'https://www.obscuriboxd.com').origin
const executablePath = process.env.CHROME_BIN || execFileSync('which', ['google-chrome'], { encoding: 'utf8' }).trim()
const browser = await chromium.launch({ executablePath })
try {
  const context = await browser.newContext({ viewport: { width: 390, height: 850 }, serviceWorkers: 'block' })
  const violations = []
  let downloads = 0
  await context.route('**/*', route => {
    const request = route.request()
    const url = new URL(request.url())
    const local = url.origin === origin
    const read = request.method() === 'GET'
    const catalogue = url.pathname === '/catalogue.json.gz'
    // Block analytics, fonts, remote posters and all writes. Never send the fixture.
    if (local && url.pathname.startsWith('/_vercel/')) return route.abort()
    if (!read || url.pathname.startsWith('/api/') || url.href.includes('filmfixture') ||
        (!local && request.resourceType() !== 'image' && !url.hostname.endsWith('.googleapis.com')) ||
        /(?:onrender\.com|example\.invalid|letterboxd\.com)$/.test(url.hostname)) {
      violations.push(request.method() + ' ' + url.origin + url.pathname)
      return route.abort()
    }
    if (!local) return route.abort()
    if (catalogue) downloads++
    return route.continue()
  })

  // Select 73 rows from this deployment. The median is above the curve's
  // 5M cutoff and these films have no country or age bonus, so the score is 5.
  const response = await context.request.get(origin + '/catalogue.json.gz', { maxRedirects: 0 })
  assert.equal(response.status(), 200)
  const bytes = await response.body()
  const films = JSON.parse(bytes[0] === 31 ? gunzipSync(bytes) : bytes)
    .filter(f => f.year >= 1980 && f.production_countries.includes('USA') &&
      f.letterboxd_watches > 0 && /^[a-z0-9_-]+$/.test(f.slug))
    .sort((a, b) => b.letterboxd_watches - a.letterboxd_watches).slice(0, 73)
  assert.equal(films.length, 73)
  assert.ok(films[36].letterboxd_watches >= 5_000_000, 'Refresh the score fixture for this catalogue')

  const csv = rated => strToU8(['Date,Name,Year,Letterboxd URI' + (rated ? ',Rating' : ''),
    ...films.map(f => `2026-01-01,${f.slug},${f.year},https://letterboxd.com/film/${f.slug}/${rated ? ',3.5' : ''}`)].join('\n'))
  const zip = { name: 'fixture.zip', mimeType: 'application/zip', buffer: Buffer.from(zipSync({
    'watched.csv': csv(false), 'ratings.csv': csv(true),
  })) }
  const files = [2, 1].map(page => {
    const root = 'https://letterboxd.com/filmfixture/films/'
    const items = films.slice((page - 1) * 72, page * 72).map(f =>
      `<li data-film-slug="${f.slug}"><span class="rating rated-7"></span></li>`).join('')
    const pager = page === 1 ? `<a class="next" href="${root}page/2/">Older</a>`
      : '<div class="paginate-disabled"><span class="next">Older</span></div>'
    return { name: `page-${page}.html`, mimeType: 'text/html', buffer: Buffer.from(
      `<link rel="canonical" href="${root}page/${page}/"><img src="https://example.invalid/trap">
       <ul class="poster-list">${items}</ul><div class="pagination">${pager}</div>`) }
  })

  for (const saved of [false, true]) {
    downloads = 0
    const page = await context.newPage()
    page.on('pageerror', error => violations.push(error.message))
    await page.goto(origin, { waitUntil: 'load' })
    await page.locator('summary').click()
    const input = page.locator('input[type=file]')
    if (saved) {
      await page.getByRole('button', { name: 'Saved film pages' }).click()
      await page.getByPlaceholder('@username', { exact: true }).fill('filmfixture')
      await page.getByPlaceholder('Film count').fill('73')
      await input.setInputFiles(files.slice(0, 1))
      await page.getByText(/You selected 1/).waitFor()
      assert.equal(downloads, 0)
    }
    await input.setInputFiles(saved ? files : zip)
    await page.getByText(saved ? /Local snapshot · 2 saved pages/ : /Your Letterboxd export/).waitFor()
    await page.getByText(/watch counts for 73 of 73/).waitFor()
    await page.getByText('3.5★', { exact: true }).waitFor()
    const score = page.getByText('obscurity', { exact: true }).locator('..').locator('span').first()
    await score.filter({ hasText: /^5$/ }).waitFor()
    assert.equal(downloads, 1)
    await page.close()
    assert.deepEqual(violations, [])
    console.log('PASS', saved ? 'saved HTML pages' : 'ZIP export', '73/73 films, 3.5 stars, score 5, no uploads')
  }
} finally {
  await browser.close()
}
