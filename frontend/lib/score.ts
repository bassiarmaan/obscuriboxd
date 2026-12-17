import type { AnalysisResult, Film } from '../app/page'
import type { readExport } from './letterboxd'

export type ExportRows = Awaited<ReturnType<typeof readExport>>
export type CatalogueEntry = {
  title: string
  slug: string
  year: number | null
  letterboxd_watches: number | null
  catalogue_date?: string | null
  director: string | null
  poster_path: string | null
  genres: string[]
  production_countries: string[]
}

// Keep these anchors and the median calculation in sync with backend/calculator.py.
const curve = [
  [5_000_000, 5], [3_500_000, 10], [2_500_000, 18], [2_000_000, 25],
  [1_500_000, 33], [1_200_000, 39], [1_000_000, 45], [800_000, 51],
  [600_000, 56], [450_000, 61], [300_000, 67], [200_000, 72],
  [100_000, 78], [50_000, 84], [25_000, 89], [10_000, 94], [5_000, 97], [1_000, 99],
]

function obscurity(count: number) {
  if (!count) return 100
  if (count >= curve[0][0]) return curve[0][1]
  for (let i = 1; i < curve.length; i++) {
    const [low, highScore] = curve[i]
    if (count < low) continue
    const [high, lowScore] = curve[i - 1]
    return lowScore + (high - count) / (high - low) * (highScore - lowScore)
  }
  return 99
}

// Python rounds exact ties to even. Only binary-exact ties need adjustment.
function round(value: number, digits = 1) {
  const binary = value * 2 ** (digits + 1)
  if (Number.isInteger(binary) && binary % 2 === 1) {
    const scaled = value * 10 ** digits
    return (Math.floor(scaled) % 2 ? Math.ceil(scaled) : Math.floor(scaled)) / 10 ** digits
  }
  return Number(value.toFixed(digits))
}

function titleKey(title: string, year: number) {
  return year + ':' + title.normalize('NFKC').toLowerCase().replace(/ß/g, 'ss')
    .replace(/ς/g, 'σ').replace(/’/g, "'").trim().replace(/\s+/g, ' ')
}

const decade = (year: number) => Math.floor(year / 10) * 10 + 's'
type Counter = Map<string, number>
function add(counter: Counter, key: string) {
  counter.set(key, (counter.get(key) ?? 0) + 1)
}
function top(counter: Counter, limit = counter.size) {
  return Object.fromEntries(Array.from(counter).sort((a, b) => b[1] - a[1]).slice(0, limit))
}

function moods(genres: Counter) {
  const groups = {
    'Dark & Intense': ['Horror', 'Thriller', 'Crime', 'War', 'Mystery'],
    'Fun & Light': ['Comedy', 'Animation', 'Family', 'Music'],
    'Emotional & Deep': ['Drama', 'Romance', 'History'],
    'Adventurous': ['Action', 'Adventure', 'Science Fiction', 'Fantasy', 'Western'],
    'Thought-Provoking': ['Documentary', 'Mystery', 'Science Fiction'],
  }
  const counts: Record<string, number> = {}
  let total = 0
  for (const [mood, names] of Object.entries(groups)) {
    counts[mood] = names.reduce((n, genre) => n + (genres.get(genre) ?? 0), 0)
    total += counts[mood]
  }
  if (total) for (const key of Object.keys(counts)) counts[key] = round(counts[key] / total * 100)
  return counts
}

export function scoreFilms(films: ExportRows, catalogue: CatalogueEntry[], saved?: { username: string, pages: number }): AnalysisResult & { median_watches: number | null } {
  if (!films.length || films.length > 30_000) throw new Error('Choose an export with 1 to 30,000 films.')
  const bySlug = new Map<string, CatalogueEntry>()
  const byTitle = new Map<string, CatalogueEntry | null>()
  for (const entry of catalogue) {
    if (entry.slug) bySlug.set(entry.slug, entry)
    if (entry.title && entry.year) {
      const key = titleKey(entry.title, entry.year)
      // A short boxd.it URL cannot disambiguate two films with the same title and year.
      byTitle.set(key, byTitle.has(key) ? null : entry)
    }
  }

  const ranked: (Film & { watches: number })[] = []
  const genres: Counter = new Map(), countries: Counter = new Map(), directors: Counter = new Map()
  const decades: Counter = new Map(), ratings: Counter = new Map()
  let oldest: string | null = null
  let classic = 0, international = 0, rated = 0, stars = 0
  for (const row of films) {
    const match = row.slug ? bySlug.get(row.slug) : row.year ? byTitle.get(titleKey(row.title, row.year)) : null
    const year = match?.year ?? row.year
    if (year) add(decades, decade(year))
    if (year && year < 1980) classic++
    if (row.user_rating != null) {
      add(ratings, row.user_rating.toFixed(1))
      stars += row.user_rating
      rated++
    }
    if (!match) continue
    if (match.director) add(directors, match.director)
    for (const genre of match.genres) add(genres, genre)
    const places = match.production_countries
    for (const place of places) add(countries, place)
    if (places.length && !places.some(c => ['USA', 'United States of America', 'UK', 'United Kingdom'].includes(c))) international++
    const watches = match.letterboxd_watches
    if (watches != null && Number.isInteger(watches) && watches >= 0) {
      if (match.catalogue_date && (!oldest || match.catalogue_date < oldest)) oldest = match.catalogue_date
      ranked.push({ watches, title: match.title || row.title, year: year ?? 0,
        director: match.director ?? '', poster_path: saved ? '' : match.poster_path ?? '' })
    }
  }

  ranked.sort((a, b) => a.watches - b.watches)
  const total = films.length
  const covered = ranked.length
  const missing = total - covered
  const bonus = Math.min(1.5, international / total * 3) + Math.min(1.5, classic / total * 3)
  const score = (count: number) => round(Math.min(100, obscurity(count) + bonus))
  // Bound the median by placing all unknown films at either end of the sorted list.
  function median(size: number, offset = 0) {
    const at = (i: number) => ranked[i - offset]?.watches ?? (i < offset ? 0 : 2 * curve[0][0])
    return (at(Math.floor((size - 1) / 2)) + at(Math.floor(size / 2))) / 2
  }
  const middle = covered ? median(covered) : null
  const picks: Record<string, (Film & { obscurity_score: number })[]> = {}
  for (const film of ranked) {
    if (!film.year) continue
    const group = picks[decade(film.year)] ??= []
    if (group.length < 5) group.push({ ...film, obscurity_score: round(obscurity(film.watches)) })
  }
  return {
    username: saved?.username ?? 'export', data_source: saved ? 'saved_pages' : 'export', is_partial_data: false,
    data_note: saved
      ? `Local snapshot · ${saved.pages} saved ${saved.pages === 1 ? 'page' : 'pages'} · Based on the files and film total you supplied.`
      : 'Letterboxd export · Calculated in your browser.',
    obscurity_score: middle === null ? null : score(middle), median_watches: middle,
    watch_count_coverage: covered, total_films: total, oldest_catalogue_entry: oldest,
    score_range: missing ? [score(median(total)), score(median(total, missing))] : null,
    average_rating: rated ? round(stars / rated, 2) : null,
    rating_distribution: Object.fromEntries(Array.from(ratings).sort()),
    top_genres: top(genres, 10), decade_breakdown: Object.fromEntries(Array.from(decades).sort()),
    country_breakdown: top(countries), director_counts: top(directors, 10), mood_analysis: moods(genres),
    most_obscure_films: ranked.slice(0, 5), most_mainstream_films: ranked.slice(-5).reverse(),
    films_by_decade: picks,
  }
}
