'use client'

import { useState } from 'react'
import type { AnalysisResult } from '@/app/page'

type Props = {
  onResult: (result: AnalysisResult) => void
  expanded?: boolean
}

export default function ExportImport({ onResult, expanded = false }: Props) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function analyze(file: File) {
    setError('')
    setBusy(true)
    try {
      const { readExport } = await import('@/lib/letterboxd')
      const films = await readExport(file)
      const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'
      const response = await fetch(`${apiUrl}/analyze/import`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: 'export', films }),
        signal: AbortSignal.timeout(90000),
      })
      const data = await response.json().catch(() => null)
      if (!response.ok || data?.data_source !== 'export') {
        throw new Error(typeof data?.detail === 'string' ? data.detail : 'Could not analyze this export. Please try again.')
      }
      onResult(data)
      window.scrollTo(0, 0)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not read this export.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <details open={expanded || undefined} className="mt-4 text-sm text-lb-text">
      <summary className="cursor-pointer font-semibold text-lb-green">Import your full Letterboxd history</summary>
      <div className="mt-3 space-y-3">
        <p>
          <a className="text-lb-white underline" href="https://letterboxd.com/settings/data/" target="_blank" rel="noopener noreferrer">Export your data from Letterboxd</a>, then choose the ZIP or watched.csv. Choose the ZIP to include ratings.
        </p>
        <p className="text-xs">Your browser opens the file locally and sends only film titles, years, slugs and ratings for analysis.</p>
        <label className="relative inline-block rounded-md bg-lb-green px-4 py-2 font-semibold text-lb-darker focus-within:ring-2 focus-within:ring-white">
          {busy ? 'Analyzing films…' : 'Choose ZIP or watched.csv'}
          <input type="file" accept=".zip,.csv" disabled={busy} className="absolute inset-0 w-full cursor-pointer opacity-0"
            onChange={event => {
              const file = event.currentTarget.files?.[0]
              event.currentTarget.value = ''
              if (file) void analyze(file)
            }} />
        </label>
        {error && <p role="alert" className="text-red-300">{error}</p>}
      </div>
    </details>
  )
}
