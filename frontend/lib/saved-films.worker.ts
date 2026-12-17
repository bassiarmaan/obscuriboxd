import { readSavedFilms } from './saved-films'
import { scoreExport } from './catalogue'

// Run a single import in isolation. Only the catalogue and local code are
// fetched. The documents never enter a live DOM or the public profile cache.
self.onmessage = async ({ data }: MessageEvent<{files: File[], username: string, total: number}>) => {
  try {
    const { files, username, total } = data
    const films = await readSavedFilms(files, username, total)
    const result = await scoreExport(films, { username, pages: files.length })
    self.postMessage({ result })
  } catch (err) {
    self.postMessage({ error: err instanceof Error ? err.message : 'Unable to read these saved film pages.' })
  }
}
