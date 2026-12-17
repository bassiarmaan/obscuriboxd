'use client'

import { useEffect, useRef, useState } from 'react'
import { useIsPresent } from 'framer-motion'
import { normalizeUsername } from '@/lib/username'
import type { AnalysisResult } from '@/app/page'

type Props = {
  initialUsername?: string
  onResult: (result: AnalysisResult) => void
}

export default function SavedPages({ initialUsername, onResult }: Props) {
  const [handle, setHandle] = useState(initialUsername ?? '')
  const [total, setTotal] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const stop = useRef<(() => void) | null>(null)
  const present = useIsPresent()
  useEffect(() => () => stop.current?.(), [present])

  const username = normalizeUsername(handle)
  const count = Number(total)
  const validCount = /^\d{1,5}$/.test(total) && Number.isInteger(count) && count >= 1 && count <= 30000
  const pages = Math.ceil(count / 72)
  const canChoose = !!username && validCount && !busy && present

  function analyze(files: File[]) {
    if (!username || !canChoose || !files.length) return
    setError('')
    if (files.length !== pages) {
      setError(`For ${count.toLocaleString()} films, select ${pages === 1 ? 'one HTML file' : `all ${pages} HTML files together`}. You selected ${files.length}.`)
      return
    }
    try {
      const worker = new Worker(new URL('../lib/saved-films.worker.ts', import.meta.url), { type: 'module' })
      setBusy(true)
      const finish = (message?: string, result?: AnalysisResult) => {
        if (stop.current !== cancel) return
        cancel()
        setBusy(false)
        if (message) setError(message)
        if (result) {
          onResult(result)
          window.scrollTo(0, 0)
        }
      }
      const timer = setTimeout(() => finish('Reading these pages took too long. Try a Letterboxd export instead.'), 60000)
      const cancel = () => {
        clearTimeout(timer)
        worker.terminate()
        stop.current = null
      }
      stop.current = cancel
      worker.onmessage = ({ data }) => finish(data.error, data.result)
      worker.onerror = () => finish('Could not read these files. Try your Letterboxd export instead.')
      worker.postMessage({ files, username, total: count })
    } catch {
      stop.current?.()
      setBusy(false)
      setError('Your browser could not open the page reader. Try a Letterboxd export instead.')
    }
  }

  const inputClass = 'mt-1 w-full rounded-md border border-lb-border bg-lb-darker px-3 py-2 text-base text-lb-white focus:border-lb-green focus:outline-none'
  return (
    <div className="space-y-3 text-left text-sm text-lb-text">
      <p><strong className="text-lb-white">Beta</strong> · Use a complete set of public Films pages. Files stay on this device.</p>
      <div className="grid grid-cols-2 gap-3">
        <label>Username
          <input className={inputClass} autoComplete="off" spellCheck="false" disabled={busy} value={handle}
            placeholder="@username" onChange={e => { setHandle(e.target.value); setError('') }} />
        </label>
        <label>Films watched
          <input className={inputClass} inputMode="numeric" disabled={busy} value={total}
            placeholder="Film count" onChange={e => { setTotal(e.target.value.trim()); setError('') }} />
        </label>
      </div>
      {handle && !username && <p className="text-red-300">Enter a Letterboxd username or profile link.</p>}
      {total && !validCount && <p className="text-red-300">Enter the exact film count from 1 to 30,000.</p>}
      <ol className="list-decimal space-y-1 pl-5">
        <li>{username
          ? <a className="text-lb-white underline" href={`https://letterboxd.com/${username}/films/`} target="_blank" rel="noopener noreferrer">Open @{username}’s Films page</a>
          : 'Open the profile’s Films page'} and enter its total above. Leave the list unfiltered.</li>
        <li>In desktop Chrome, let each grid load and save {validCount ? (pages === 1 ? 'the page' : `all ${pages} pages`) : 'each page'} as “Webpage, Complete”. Give each file a different name.</li>
        <li>Choose just the HTML files together. We’ll check the page sequence and film count before scoring.</li>
      </ol>
      <label className={`relative inline-block rounded-md bg-lb-green px-4 py-2 font-semibold text-lb-darker focus-within:ring-2 focus-within:ring-white ${canChoose ? '' : 'opacity-50'}`}>
        {busy ? 'Checking saved pages…' : 'Choose HTML files'}
        <input type="file" multiple accept=".html,.htm" disabled={!canChoose} className="absolute inset-0 w-full cursor-pointer opacity-0"
          onChange={e => {
            const files = Array.from(e.target.files ?? [])
            e.target.value = ''
            analyze(files)
          }} />
      </label>
      {busy && <button type="button" className="ml-3 text-lb-white underline" onClick={() => { stop.current?.(); setBusy(false) }}>Cancel</button>}
      {error && <p role="alert" className="text-red-300">{error}</p>}
    </div>
  )
}
