import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readSavedFilms } from '../lib/saved-films.ts'

const root = 'https://letterboxd.com/member/films/'
const last = '<div class="pagination"><div class="paginate-disabled"><span class="next">Older</span></div></div>'
const next = '<div class="pagination"><a class="next" href="/member/films/page/2/">Older</a></div>'
const chrome = url => '<!DOCTYPE html>\n<!-- saved from url=(0042)' + url + ' -->'
const canonical = url => '<link rel="canonical" href="' + url + '">'
const og = url => '<meta property="og:url" content="' + url + '">'
const html = (origin, posters, navigation = '') => new File([
  origin, '<body><ul class="poster-list">', posters, '</ul>', navigation, '</body>',
], 'Films.html')
const grid = (size, start = 1) => Array.from({length:size}, (_,i) =>
  '<li><div data-target-link="/film/film-' + (i+start) + '/" data-item-name="Film (2010)"></div></li>').join('')
const read = (files, total = 73) => readSavedFilms(files, 'member', total)

test('Chrome, canonical and OG single-page saves parse inertly with per-poster ratings', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', () => { throw Error('unexpected network access') })
  const posters = `
    <li><div data-target-link="/film/one/" data-item-name="One (1991)"></div></li>
    <li data-film-slug="two"><p class="poster-viewingdata"><span class="rating rated-7"></span></p></li>
    <li><a href="https://letterboxd.com/film/three/"><img src="https://example.org/" alt="Poster for Three (1993)"></a><p>★★½</p></li>`
  for (const origin of [chrome(root), canonical(root), og(root), chrome(root) + canonical(root + 'page/1/')]) {
    const rows = await read([html(origin, posters, '<script>fetch("https://example.org")</script>')], 3)
    assert.deepEqual(rows.map(f => f.slug), ['one', 'two', 'three'])
    assert.deepEqual(rows.map(f => f.user_rating), [null, 3.5, 2.5])
    assert.equal(rows[2].year, 1993)
  }
  assert.equal(fetch.mock.callCount(), 0)
})

const second = html(chrome(root+'page/2/'), grid(1, 73), last)
test('sorts saved files by page and accepts verified absolute and relative pagination', async () => {
  for (const links of [next, next.replace('href="/', 'href="https://letterboxd.com/')]) {
    const first = html(chrome(root), grid(72), links)
    const rows = await read([second, first])
    assert.equal(rows[0].slug, 'film-1')
    assert.equal(rows[72].slug, 'film-73')
  }
})

test('rejects unverifiable origins, mixed users, filtered pages and bad grids', async () => {
  for (const origin of ['', chrome(root + 'sort/rating/'), chrome(root + '?sort=year'), chrome(root.replace('member', 'other')),
    canonical(root.replace('.com', '.com.example.org')), chrome(root) + canonical(root + 'page/2/')]) {
    await assert.rejects(read([html(origin, grid(1))], 1))
  }
  for (const poster of ['<li></li>', '<li data-film-slug="one"><div data-film-slug="two"></div></li>']) {
    await assert.rejects(read([html(chrome(root), poster)], 1))
  }
})

test('rejects missing pages, duplicates, short pages, or unverifiable navigation', async () => {
  const first = html(chrome(root), grid(72), next)
  for (const files of [[first], [first, first], [first, html(og(root+'page/2/'), grid(1), last)],
    [html(chrome(root), grid(71), next),second], [html(chrome(root), grid(72)),second],
    [html(chrome(root), grid(72), next.replace('/2/', '/3/')),second],
    [first,html(chrome(root + 'page/2/'), grid(1, 73))]]) {
    await assert.rejects(read(files))
  }
  for (const links of [next, last + next, '<div class="pagination"></div>']) {
    await assert.rejects(read([html(chrome(root), grid(1), links)], 1))
  }
  await assert.rejects(read([html(chrome(root), grid(72))], 72))
  assert.equal((await read([html(chrome(root), grid(72), last)], 72)).length, 72)
})

test('size and count limits apply before file access', async () => {
  await assert.rejects(read([{name:'page.html', size:5 * 1024 * 1024}], 1), /128 MB/)
  await assert.rejects(read([], 30001), /30,000/)
})

test('a saved page address disambiguates generic social tags and preserves numeric film identifiers', async () => {
  const first = html(chrome(root), grid(72), next)
  const secondPage = html(chrome(root + 'page/2/') + canonical(root) + og('https://letterboxd.com/member/'),
    '<li><div data-target-link="/film/film:151796/"></div></li>', last)
  const rows = await read([first, secondPage])
  assert.equal(rows[72].slug, 'film:151796')
  await assert.rejects(read([first, html(chrome(root + 'page/2/') + og('https://letterboxd.com/other/'),
    grid(1, 73), last)]))
})

test('member film links must belong to the chosen profile and agree with the poster', async () => {
  const saved = target => html(chrome(root), `<li><div data-target-link="${target}" data-item-slug="one"></div></li>`)
  for (const link of ['/member/film/one/', 'https://letterboxd.com/Member/film/one/']) {
    assert.equal((await read([saved(link)], 1))[0].slug, 'one')
  }
  for (const link of ['/other/film/one/', '/member/film/two/', 'https://example.org/member/film/one/']) {
    await assert.rejects(read([saved(link)], 1))
  }
})
