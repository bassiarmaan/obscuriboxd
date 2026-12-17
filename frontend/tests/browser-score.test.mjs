import assert from 'node:assert/strict'
import test from 'node:test'
import { scoreFilms } from '../lib/score.ts'

const row = { title: "It's Me", year: 2010, slug: null, user_rating: 4.0 }
const entry = { title: 'It’s   ME', year: 2010, slug: 'its-me', letterboxd_watches: 200000,
  catalogue_date: '2025-03-01', director: 'A', genres: ['Mystery'], production_countries: ['USA'], poster_path: null }

test('matches unique title and year, resolves slug first and normalizes titles', () => {
  const catalogue = [entry, { ...entry, title: 'Other', slug: 'other', letterboxd_watches: 400000 }]
  const data = scoreFilms([row, { ...row, slug: 'other', user_rating: 3.5 }], catalogue)
  assert.equal(data.watch_count_coverage, 2)
  assert.equal(data.oldest_catalogue_entry, '2025-03-01')
  assert.equal(data.median_watches, 300000)
  assert.equal(data.obscurity_score, 67)
  assert.equal(data.score_range, null)
  assert.equal(data.average_rating, 3.75)
  assert.deepEqual(data.rating_distribution, { '4.0': 1, '3.5': 1 })
  assert.equal(data.mood_analysis['Thought-Provoking'], 50)
  assert.equal(data.films_by_decade['2010s'][0].watches, 200000)
  assert.equal(data.most_mainstream_films[0].title, 'Other')
})

test('unknown counts and ambiguous title matches produce no score or fabricated rankings', () => {
  const data = scoreFilms([row, { ...row, slug: 'other' }, { ...row, year: 2009 }],
    [entry, { ...entry, slug: 'other', letterboxd_watches: null }])
  assert.equal(data.obscurity_score, null)
  assert.equal(data.median_watches, null)
  assert.deepEqual(data.score_range, [5, 100])
  assert.equal(data.watch_count_coverage, 0)
  assert.deepEqual(data.most_obscure_films, [])
  assert.equal(data.average_rating, 4)
  assert.deepEqual(data.decade_breakdown, {'2000s': 1, '2010s': 2})
})

test('bounds use the full list, while the score uses known counts plus the diversity bonus', () => {
  const data = scoreFilms([row, { ...row, year: 1940 }], [{ ...entry, production_countries: ['Italy'] }])
  assert.equal(data.obscurity_score, 75)
  assert.deepEqual(data.score_range, [8, 81])
  assert.equal(data.watch_count_coverage, 1)
})

test('measured zero is retained, rankings are capped, and all countries count', () => {
  const catalogue = Array.from({length: 12}, (_, i) => ({
    ...entry, slug: String(i), production_countries: [String(i)], letterboxd_watches: i,
  }))
  const data = scoreFilms(catalogue.map(({slug}) => ({...row, slug})), catalogue)
  assert.equal(data.watch_count_coverage, 12)
  assert.equal(data.most_obscure_films[0].watches, 0)
  assert.equal(data.most_obscure_films.length, 5)
  assert.equal(data.most_mainstream_films[0].watches, 11)
  assert.equal(Object.keys(data.country_breakdown).length, 12)
})

test('saved snapshots have a separate label, no remote posters and the same measured score', () => {
  const catalogue = [{ ...entry, poster_path: 'https://example.org/poster.jpg' }]
  const expected = scoreFilms([row], catalogue)
  const actual = scoreFilms([row], catalogue, { username: 'guest', pages: 1 })
  assert.equal(actual.username, 'guest')
  assert.equal(actual.data_source, 'saved_pages')
  assert.match(actual.data_note, /Local snapshot/)
  assert.equal(actual.obscurity_score, expected.obscurity_score)
  assert.equal(actual.most_obscure_films[0].poster_path, '')
  assert.equal(actual.films_by_decade['2010s'][0].poster_path, '')
})
