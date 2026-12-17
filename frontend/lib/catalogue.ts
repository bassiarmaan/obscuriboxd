import { gunzipSync } from 'fflate'
import { scoreFilms, type CatalogueEntry, type ExportRows } from './score'

export async function scoreExport(films: ExportRows, saved?: { username: string, pages: number }) {
  let catalogue: CatalogueEntry[]
  try {
    const response = await fetch('/catalogue.json.gz', { credentials: 'omit' })
    if (!response.ok) throw new Error()
    const bytes = new Uint8Array(await response.arrayBuffer())
    // A host with Content-Encoding: gzip may already have decompressed the response.
    const json = bytes[0] === 0x1f && bytes[1] === 0x8b ? gunzipSync(bytes) : bytes
    catalogue = JSON.parse(new TextDecoder().decode(json))
    if (!Array.isArray(catalogue) || !catalogue.length) throw new Error()
  } catch {
    throw new Error('Could not load the film catalogue. Check your connection and try again.')
  }
  return scoreFilms(films, catalogue, saved)
}
