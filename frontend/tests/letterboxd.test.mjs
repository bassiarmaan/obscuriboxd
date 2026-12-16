// node --experimental-strip-types --test tests/letterboxd.test.mjs
import test from 'node:test'
import assert from 'node:assert/strict'
import { strToU8, zipSync } from 'fflate'
import { readExport } from '../lib/letterboxd.ts'

const header = 'Date,Name,Year,Letterboxd URI'
const row = '2020-01-01,"Paris, Texas",1984,https://boxd.it/Ab2'
const csv = new File(['\uFEFF', header, '\r\n', row, '\r\n', row], 'watched.csv')

test('deduplicates by URI, supports quoted titles, and excludes dates and links', async () => {
  assert.deepEqual(await readExport(csv), [{title: 'Paris, Texas', year: 1984, slug: null, user_rating: null}])
})

test('export merges ratings, handles missing years and ignores private files', async () => {
  const zip = zipSync({
    'watched.csv': strToU8(header + '\n' + row + '\n,Another,,https://letterboxd.com/film/another/'),
    'ratings.csv': strToU8(header + ',Rating\n' + row + ',4.5'),
    'reviews.csv': strToU8('secret'),
  })
  assert.deepEqual(await readExport(new File([zip], 'export.zip')), [
    {title: 'Paris, Texas', year: 1984, slug: null, user_rating: 4.5},
    {title: 'Another', year: null, slug: 'another', user_rating: null},
  ])
})

test('rejects missing and malformed data', async () => {
  await assert.rejects(readExport(new File([csv], 'watchlist.csv')), /watchlist/)
  for (const text of ['', header, header + '\n' + row + ',bad', header + '\n,Name,2000,file:///etc']) {
    await assert.rejects(readExport(new File([text], 'watched.csv')))
  }
  await assert.rejects(readExport(new File(['junk'], 'broken.zip')))
  await assert.rejects(readExport(new File([zipSync({})], 'empty.zip')))
})

test('limits CSV rows', async () => {
  await assert.rejects(readExport(new File([header, ('\n'+row).repeat(30001)], 'watched.csv')), /30,000/)
})
