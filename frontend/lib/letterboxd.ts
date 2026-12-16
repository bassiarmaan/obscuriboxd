import { unzipSync } from 'fflate'
import Papa from 'papaparse'

const MAX_ROWS = 30000
const MAX_CSV = 10 * 1024 * 1024

function extract(bytes: Uint8Array) {
  const paths = new Map<string, string>()
  let files
  try {
    files = unzipSync(bytes, {
      filter({ name, originalSize }) {
        // Ignore reviews, lists, profile info and all other private export data.
        const match = /^(?:[^/]+\/)?(watched|ratings)\.csv$/i.exec(name)
        if (!match) return false
        const key = match[1].toLowerCase()
        if (paths.has(key) || originalSize > MAX_CSV) throw new Error()
        paths.set(key, name)
        return true
      },
    })
  } catch {
    throw new Error('Invalid or oversized export. Try selecting watched.csv from the ZIP.')
  }
  const watched = paths.get('watched')
  const ratings = paths.get('ratings')
  if (!watched) throw new Error('This ZIP has no watched.csv. Choose a Letterboxd data export.')
  return { watched: files[watched], ratings: ratings ? files[ratings] : undefined }
}

function parse(bytes: Uint8Array, rated: boolean) {
  const invalid = new Error(rated ? 'Invalid ratings.csv in this export.' : 'Select a Letterboxd watched.csv or export ZIP.')
  if (bytes.length > MAX_CSV) throw invalid
  const result = Papa.parse<string[]>(new TextDecoder().decode(bytes), {
    delimiter: ',', skipEmptyLines: 'greedy', preview: MAX_ROWS + 2,
  })
  const [headers, ...rows] = result.data
  if (!headers || result.errors.length) throw invalid
  if (rows.length > MAX_ROWS) throw new Error('Imports are limited to 30,000 films.')
  const name = headers.indexOf('Name')
  const year = headers.indexOf('Year')
  const uri = headers.indexOf('Letterboxd URI')
  const rating = headers.indexOf('Rating')
  if (name < 0 || year < 0 || uri < 0 || rated !== (rating >= 0)) throw invalid
  return rows.map(row => {
    if (row.length !== headers.length) throw invalid
    const title = row[name].trim()
    const date = row[year].trim()
    const link = row[uri].trim().replace(/\/$/, '')
    const slug = /^https?:\/\/(?:www\.)?letterboxd\.com\/film\/([\w-]+)$/i.exec(link)?.[1] ?? null
    if (!slug && !/^https?:\/\/boxd\.it\/[a-z0-9]+$/i.test(link)) throw invalid
    if (!title || (date && !/^\d{4}$/.test(date))) throw invalid
    const score = rated ? Number(row[rating]) : null
    if (score !== null && (!Number.isInteger(score * 2) || score < 0.5 || score > 5)) throw invalid
    return { link, title, year: date ? Number(date) : null, slug, user_rating: score }
  })
}

export async function readExport(file: File) {
  // A watchlist has the same columns as watched.csv but contains unwatched films.
  if (/^watchlist\.csv$/i.test(file.name)) throw new Error('Choose watched.csv, not your watchlist.')
  if (file.size > 50 * 1024 * 1024) throw new Error('This file exceeds 50 MB. Select watched.csv instead.')
  const bytes = new Uint8Array(await file.arrayBuffer())
  const { watched, ratings } = /\.zip$/i.test(file.name)
    ? extract(bytes)
    : { watched: bytes, ratings: undefined }
  const scores = new Map<string, number | null>()
  if (ratings) {
    for (const row of parse(ratings, true)) scores.set(row.link, row.user_rating)
  }
  const films = new Map<string, Omit<ReturnType<typeof parse>[number], 'link'>>()
  for (const { link, ...film } of parse(watched, false)) {
    films.set(link, { ...film, user_rating: scores.get(link) ?? null })
  }
  if (!films.size) throw new Error('No films found in watched.csv.')
  return Array.from(films.values())
}
