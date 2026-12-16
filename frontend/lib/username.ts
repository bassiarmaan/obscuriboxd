// Extract only the username. Never send a pasted URL's query or fragment.
export function normalizeUsername(input: string): string | null {
  const value = input.trim()
  const handle = /^@?([a-z0-9_]{1,40})$/i.exec(value)
  const profile = /^(?:https?:\/\/)?(?:www\.)?letterboxd\.com\/([a-z0-9_]{1,40})(?:\/films)?\/?(?:[?#].*)?$/i.exec(value)
  return (handle ?? profile)?.[1].toLowerCase() ?? null
}
