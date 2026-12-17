import test from 'node:test'
import assert from 'node:assert/strict'
import { lookup } from '../lib/profile-cache.ts'

const full = { status: 200, body: {
  username: 'viewer', data_source: 'full_scrape', is_partial_data: false, obscurity_score: 20,
  total_films: 120, watch_count_coverage: 119, most_obscure_films: [], most_mainstream_films: [], country_breakdown: {}
} }
const partial = { status: 200, body: {
  ...full.body, is_partial_data: true, data_source: 'rss_fallback', total_films: 10,
} }
const error = status => ({ status, body: { detail: 'Unavailable' } })
function fixture() {
  const saved = new Map()
  const cache = {
    async get(key) { return saved.get(key) },
    async set(key, value, options) {
      assert.equal(options.ttl, 86400)
      saved.set(key, value)
    },
    async delete(key) { saved.delete(key) },
  }
  let time = 0
  return {
    cache, saved, now: () => time,
    tick(ms) { time += ms },
    load(value, refresh = false) {
      return lookup('viewer', refresh, cache, async () => value, () => time)
    },
  }
}

test('only verified complete public results are cached', async () => {
  const f = fixture()
  for (const body of [partial.body, {...full.body, data_source: 'export'}, {...full.body, username:'other'},
    {...full.body, watch_count_coverage:0}, {...full.body, obscurity_score:null}]) {
    await f.load({ status:200, body })
    assert.equal(f.saved.size, 0)
  }
  await f.load(full)
  assert.equal(f.saved.size, 1)
  const hit = await lookup('viewer', false, f.cache, () => { throw Error('unexpected refresh') }, () => 2000)
  assert.equal(hit.body.stale, false)
  assert.equal(hit.body.total_films, 120)
})
test('stale copies only when refresh fails, never after 24 hours', async () => {
  const f = fixture()
  await f.load(full)
  assert.equal((await f.load(partial, true)).body.stale, true)
  f.tick(15*60*1000)
  for (const next of [error(503), partial, error(429), Promise.reject(Error('offline'))]) {
    const previous = await f.load(next)
    assert.equal(previous.body.total_films, 120)
    assert.equal(previous.body.stale, true)
    assert.equal(previous.body.cached_at, new Date(0).toISOString())
  }
  f.tick(24*3600*1000)
  assert.equal((await f.load(partial)).body.is_partial_data, true)
})
test('never restore known private or deleted profiles', async () => {
  const f = fixture()
  for (const status of [403, 404]) {
    await f.load(full)
    assert.deepEqual(await f.load(error(status),true), error(status))
    assert.equal(f.saved.size,0)
  }
})
test('cache unavailability cannot block a successful response', async () => {
  const fail = async () => {throw new Error('cache unavailable')}
  assert.deepEqual(await lookup('viewer',false,{get:fail,set:fail,delete:fail}, async()=>full), full)
  assert.deepEqual(await lookup('viewer',false,undefined, async()=>full),full)
})


test('a full refresh without counts supersedes an older score without caching an unscored result', async () => {
  const f = fixture()
  await f.load(full)
  const unknown = { status: 200, body: { ...full.body, total_films: 4, watch_count_coverage: 0, obscurity_score: null } }
  assert.deepEqual(await f.load(unknown, true), unknown)
  assert.equal(f.saved.size, 0)
  assert.deepEqual(await f.load(error(503)), error(503))
})

test('partial sources never display a score, even if the partial flag disagrees', async () => {
  const f = fixture()
  for (const data_source of ['rss_fallback', 'partial_scrape', undefined]) {
    const { body } = await f.load({ status: 200, body: {
      ...full.body, data_source, score_range: [10, 20], data_note: 'This score uses a partial profile.',
    } })
    assert.equal(body.is_partial_data, true)
    assert.equal(body.obscurity_score, null)
    assert.equal(body.score_range, null)
    assert.match(body.data_note, /need the full history/)
    assert.equal(f.saved.size, 0)
  }
})

test('a waiting request neither extends nor replaces a cached result', async () => {
  const f = fixture()
  await f.load(full)
  f.tick(15 * 60 * 1000)
  const waiting = { status: 202, body: { detail: 'Waiting' } }
  assert.deepEqual(await f.load(waiting), waiting)
  assert.equal(f.saved.size, 1)
  f.tick(24 * 3600 * 1000 - 15 * 60 * 1000 - 1000)
  const expired = await lookup('viewer', false, f.cache, async () => {
    f.tick(1500)
    return error(503)
  }, f.now)
  assert.equal(expired.status, 503)
})

const never = () => new Promise(() => {})

test('stalled cache reads and writes leave time for a live lookup', { timeout: 3000 }, async () => {
  const calls = []
  const cache = {
    get() { calls.push('get'); return never() },
    set() { calls.push('set'); return never() },
  }
  const response = await lookup('viewer', false, cache, async () => {
    calls.push('origin')
    return full
  })
  assert.deepEqual(response, full)
  assert.deepEqual(calls, ['get', 'origin', 'set'])
})

test('stalled invalidation cannot replace a private or missing response', { timeout: 3000 }, async () => {
  await Promise.all([403, 404].map(async status => {
    const f = fixture()
    await f.load(full)
    f.cache.delete = never
    f.cache.set = never
    assert.deepEqual(await f.load(error(status), true), error(status))
    f.tick(24 * 3600 * 1000)
    assert.deepEqual(await f.load(error(503)), error(503))
  }))
})

test('a late delete failure is handled and the fallback overwrite removes the old summary', { timeout: 2500 }, async () => {
  const f = fixture()
  await f.load(full)
  let rejectDelete
  f.cache.delete = () => new Promise((_, reject) => { rejectDelete = reject })
  f.cache.set = async (key, value) => f.saved.set(key, value)
  assert.deepEqual(await f.load(error(403), true), error(403))
  rejectDelete(Error('late rejection'))
  assert.deepEqual([...f.saved.values()], [{}])
  assert.deepEqual(await f.load(error(503)), error(503))
})
