import test from 'node:test'
import assert from 'node:assert/strict'
import { waitForProfile } from '../lib/profile-wait.ts'

const full = {
  username: 'viewer', data_source: 'full_scrape', is_partial_data: false,
  total_films: 120, obscurity_score: 42,
}
const pending = () => ({status: 202})
const ready = (body = full) => ({status: 200, json: async () => body})
const flush = () => new Promise(resolve => setImmediate(resolve))

function setup(t, reply, available = () => true) {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 0 })
  const controller = new AbortController()
  const fetch = t.mock.method(globalThis, 'fetch', reply)
  const result = waitForProfile('viewer', controller.signal, () => {}, available)
  const advance = async seconds => {
    await flush()
    t.mock.timers.tick(seconds * 1000)
    await flush()
  }
  return { controller, fetch, result, advance }
}

test('immediate check, bounded backoff, no checks after deadline', async t => {
  const { fetch, advance, result } = setup(t, pending)
  let count = 1
  assert.equal(fetch.mock.callCount(), count)
  const [path, options] = fetch.mock.calls[0].arguments
  assert.equal(path, '/api/profile')
  assert.deepEqual(JSON.parse(options.body), { username: 'viewer', resume: true })
  for (const seconds of [15, 30, 60, 120, 300, 300, 300, 300, 300]) {
    await advance(seconds - 1)
    assert.equal(fetch.mock.callCount(), count)
    await advance(1)
    assert.equal(fetch.mock.callCount(), ++count)
  }
  await advance(75)
  assert.equal(await result, null)
  await advance(300)
  assert.equal(fetch.mock.callCount(), count)
})

test('hidden or offline checks pause and then accept a matching full response', async t => {
  let available = false
  const {fetch, result, advance} = setup(t, () => ready(), () => available)
  await advance(15)
  assert.equal(fetch.mock.callCount(), 0)
  available = true
  await advance(15)
  assert.deepEqual(await result, full)
  await advance(300)
  assert.equal(fetch.mock.callCount(), 1)
})

test('cancel while waiting clears the timer', async t => {
  const {controller, fetch, result, advance} = setup(t, pending)
  await advance(1)
  controller.abort()
  assert.equal(await result, null)
  await advance(300)
  assert.equal(fetch.mock.callCount(), 1)
})

test('cancel while fetching aborts the request and ignores a late result', async t => {
  let resolve
  const {controller, fetch, result} = setup(t, () => new Promise(done => { resolve = done }))
  controller.abort()
  assert.equal(fetch.mock.calls[0].arguments[1].signal.aborted, true)
  resolve(ready())
  assert.equal(await result, null)
})

test('only a 202 response may continue checking', async t => {
  const replies = [{status: 404}, {status: 503}, ready({...full, stale: true}), ready({...full, username: 'other'}),
    ready({...full, data_source:'rss_fallback'}), ready({...full, is_partial_data:true})]
  const fetch = t.mock.method(globalThis, 'fetch', () => replies.shift())
  const count = replies.length
  for (let i = 0; i < count; i++) {
    assert.equal(await waitForProfile('viewer', new AbortController().signal, () => {}, () => true), null)
  }
  assert.equal(fetch.mock.callCount(), count)
})
