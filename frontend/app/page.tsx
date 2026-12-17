'use client'

import { useRef, useState } from 'react'
import ProfileWait from '@/components/ProfileWait'
import { motion, AnimatePresence } from 'framer-motion'
import UsernameInput from '@/components/UsernameInput'
import ExportImport from '@/components/ExportImport'
import Results from '@/components/Results'
import LoadingState from '@/components/LoadingState'

export type Film = {
  title: string
  year: number
  watches?: number | null
  popularity?: number | null
  director: string
  poster_path: string
}

export type AnalysisResult = {
  username: string
  obscurity_score: number | null
  watch_count_coverage: number
  oldest_catalogue_entry?: string | null
  score_range: [number, number] | null
  total_films: number
  average_rating: number | null
  top_genres: Record<string, number>
  decade_breakdown: Record<string, number>
  country_breakdown: Record<string, number>
  most_obscure_films: Film[]
  most_mainstream_films: Film[]
  director_counts: Record<string, number>
  rating_distribution: Record<string, number>
  mood_analysis: Record<string, number>
  films_by_decade: Record<string, Film[]>
  cached_at?: string
  stale?: boolean
  data_source?: string
  is_partial_data?: boolean
  data_note?: string | null
}

export default function Home() {
  const [isLoading, setIsLoading] = useState(false)
  const [isLoadingComplete, setIsLoadingComplete] = useState(false)
  const [results, setResults] = useState<AnalysisResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  const [retryUser, setRetryUser] = useState<string | null>(null)
  const wait = useRef<{ cancel: () => void }>(null)
  const cancelWait = () => wait.current?.cancel()

  const handleAnalyze = async (username: string, refresh = false) => {
    cancelWait()
    setRetryUser(null)
    setIsLoading(true)
    setIsLoadingComplete(false)
    setError(null)
    setResults(null)

    let retryable = true
    try {
      const response = await fetch('/api/profile', {
        signal: AbortSignal.timeout(125000),
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ username, refresh }),
      })

      if (!response.ok) {
        retryable = response.status === 429 || response.status >= 500
        const errorData = await response.json().catch(() => ({}))
        throw new Error(typeof errorData?.detail === 'string' ? errorData.detail : 'Profile lookup failed. Try again or import your Letterboxd export.')
      }

      const data = await response.json()
      
      if (!data || (data.obscurity_score !== null && !Number.isFinite(data.obscurity_score)) || !Number.isInteger(data.total_films)) {
        throw new Error('The profile response was incomplete. Try again or import your Letterboxd export.')
      }
      setIsLoadingComplete(true)
      
      // Let the completion animation finish before switching views.
      await new Promise(resolve => setTimeout(resolve, 500))
      
      setResults(data)
    } catch (err) {
      if (retryable) setRetryUser(username)
      if (err instanceof TypeError || err instanceof SyntaxError) {
        setError('Unable to load your profile. Check your connection, try again or import your Letterboxd export.')
      } else {
        setError(err instanceof Error ? err.message : 'Profile lookup failed. Please try again.')
      }
    } finally {
      setIsLoading(false)
      setIsLoadingComplete(false)
    }
  }

  const handleReset = () => {
    cancelWait()
    setRetryUser(null)
    setResults(null)
    setError(null)
  }

  return (
    <div className="min-h-screen flex flex-col bg-lb-darker">
      {/* Header */}
      <header className="py-4 px-6 border-b border-lb-border/50">
        <motion.div
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="flex items-center justify-between max-w-6xl mx-auto"
        >
          <button 
            onClick={handleReset}
            className="flex items-center gap-3 group focus-ring rounded-lg"
          >
            <img src="/logo1.png" alt="Obscuriboxd" className="h-8 w-auto" />
            <span className="font-display text-xl font-bold text-lb-white group-hover:text-lb-green transition-colors">
              obscuriboxd
            </span>
          </button>
          
          {results && (
            <motion.button
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              onClick={handleReset}
              className="text-sm text-lb-text hover:text-lb-green transition-colors"
            >
              ← New Search
            </motion.button>
          )}
        </motion.div>
      </header>

      {/* Main Content */}
      <div className="flex-1 flex flex-col items-center justify-center px-6 py-12">
        <AnimatePresence mode="wait">
          {!results && !isLoading && (
            <motion.div
              key="input"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0, y: -20 }}
              transition={{ duration: 0.4 }}
              className="w-full max-w-xl text-center"
            >
              {/* Title */}
              <motion.div
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.1, duration: 0.5 }}
                className="mb-8"
              >
                <h1 className="font-display text-4xl md:text-5xl font-bold text-lb-white mb-4">
                  How <span className="text-lb-green">obscure</span> is your film taste?
                </h1>
                <p className="text-lb-text text-lg">
                  Enter your Letterboxd username or paste a profile link.
                </p>
              </motion.div>

              {/* Input */}
              <motion.div
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.2, duration: 0.5 }}
              >
                <UsernameInput onSubmit={handleAnalyze} disabled={isLoading} />
                <div onChangeCapture={cancelWait}>
                  <ExportImport onResult={setResults} expanded={!!error} initialUsername={retryUser ?? undefined} />
                </div>
              </motion.div>

              {/* Error message */}
              <AnimatePresence>
                {error && (
                  <motion.div
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    role="alert"
                    className="mt-6 p-4 rounded-lg bg-red-500/10 border border-red-500/30 text-red-400 text-sm"
                  >
                    {error}
                  </motion.div>
                )}
              </AnimatePresence>

              {error && retryUser && (
                <div className="mt-3 text-sm">
                  <button type="button" onClick={() => handleAnalyze(retryUser, true)}
                    className="font-semibold text-lb-green hover:underline">Retry full profile</button>
                  <ProfileWait ref={wait} username={retryUser} onResult={setResults} />
                </div>
              )}

              {/* Features */}
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{ delay: 0.4, duration: 0.5 }}
                className="mt-12 flex flex-wrap justify-center gap-6 text-sm text-lb-text"
              >
                <div className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-lb-orange" />
                  Obscurity Score
                </div>
                <div className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-lb-green" />
                  Genre Analysis
                </div>
                <div className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-lb-blue" />
                  Film Breakdown
                </div>
              </motion.div>
            </motion.div>
          )}

          {isLoading && (
            <motion.div
              key="loading"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.3 }}
              className="w-full"
            >
              <LoadingState isComplete={isLoadingComplete} />
            </motion.div>
          )}

          {results && !isLoading && (
            <motion.div
              key="results"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.4 }}
              className="w-full max-w-6xl"
            >
              {results.cached_at && (
                <div role="status" className="mb-5 flex flex-wrap items-center justify-center gap-3 text-sm text-lb-text">
                  <span>
                    {results.stale ? 'Live update unavailable. Showing the last complete result from ' : 'Last checked '}
                    {new Date(results.cached_at).toLocaleString()}.
                  </span>
                  <button type="button" onClick={() => handleAnalyze(results.username, true)}
                    className="font-semibold text-lb-green hover:underline">Update now</button>
                </div>
              )}
              {results.is_partial_data && (
                <div role="status" className="mb-6 rounded-xl border border-amber-500/40 bg-amber-500/10 p-5 text-sm text-amber-200">
                  <h2 className="mb-1 text-base font-bold">Partial profile · {results.total_films.toLocaleString()} {results.total_films === 1 ? 'film' : 'films'}</h2>
                  {results.data_note || 'Letterboxd did not return your full profile.'}
                  <div className="mt-3">
                    <button type="button" onClick={() => handleAnalyze(results.username, true)}
                      className="rounded-md bg-lb-green px-4 py-2 font-semibold text-lb-darker">
                      Retry full profile
                    </button>
                  </div>
                  <ProfileWait ref={wait} username={results.username} onResult={setResults} />
                  <div onChangeCapture={cancelWait}>
                    <ExportImport onResult={setResults} initialUsername={results.username} />
                  </div>
                </div>
              )}
              {(results.data_source === 'export' || results.data_source === 'saved_pages') && (
                <p role="status" className="mb-4 text-center text-sm text-lb-text">{results.data_note}</p>
              )}
              <Results key={results.data_source} data={results} />
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Footer */}
      <footer className="py-4 px-6 border-t border-lb-border/50">
        <div className="max-w-6xl mx-auto flex flex-col md:flex-row items-center justify-between gap-3 text-xs text-lb-text">
          <span>Data from Letterboxd & TMDb</span>
          <div className="flex items-center gap-4">
            <a href="/about" className="hover:text-lb-green transition-colors">
              About
            </a>
            <a href="/privacy" className="hover:text-lb-green transition-colors">
              Privacy
            </a>
          </div>
        </div>
      </footer>
    </div>
  )
}
