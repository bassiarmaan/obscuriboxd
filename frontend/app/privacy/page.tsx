'use client'

import { motion } from 'framer-motion'
import Link from 'next/link'

export default function PrivacyPage() {
  return (
    <div className="min-h-screen flex flex-col bg-lb-darker">
      {/* Header */}
      <header className="py-4 px-6 border-b border-lb-border/50">
        <div className="flex items-center justify-between max-w-3xl mx-auto">
          <Link href="/" className="flex items-center gap-3 group">
            <img src="/logo1.png" alt="Obscuriboxd" className="h-8 w-auto" />
            <span className="font-display text-xl font-bold text-lb-white group-hover:text-lb-green transition-colors">
              obscuriboxd
            </span>
          </Link>
          <Link href="/" className="text-sm text-lb-text hover:text-lb-green transition-colors">
            ← Back
          </Link>
        </div>
      </header>

      {/* Main */}
      <main className="flex-1 px-6 py-10">
        <div className="max-w-3xl mx-auto">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
          >
            <h1 className="font-display text-3xl text-lb-white mb-2">Privacy Policy</h1>
            <p className="text-lb-text text-sm mb-8">Last updated: December 2026</p>

            <div className="space-y-4">
              <Section title="Data We Access">
                <p>When you use Obscuriboxd, we temporarily access:</p>
                <ul className="list-disc list-inside mt-2 space-y-1 text-lb-text">
                  <li>Your Letterboxd username</li>
                  <li>Your list of watched films</li>
                  <li>Your film ratings (if public or included in your import)</li>
                </ul>
                <p className="mt-2">For public profile lookups, our server may send the username to the site operator’s Mac to retrieve public films and ratings. This step uses no login credentials, cookies from your browser or export files.</p>
                <p className="mt-2">If you choose an export, your browser reads watched.csv and, when available, ratings.csv. The website downloads a film catalogue and calculates your score locally. It does not upload the export or its rows. Your browser may request poster images for the films shown.</p>
                <p className="mt-2">Saved film pages are processed locally. We use the username, page sequence and film count to check the selected files. The page reader does not upload your files, run their scripts or load their images. Opening the profile link takes you to Letterboxd.</p>
              </Section>

              <Section title="Data Storage">
                <p>
                  For public username searches we may cache the result, including the username and highlighted titles, for up to 24 hours. We reuse it for 15 minutes and may show a dated copy if an update fails. We do not cache raw watch histories or file imports. Service logs may include the public username and details about the request.
                </p>
              </Section>

              <Section title="Cookies">
                <p>
                  We don&apos;t use tracking cookies. Only essential cookies for site functionality may be used.
                </p>
              </Section>

              <Section title="Third Parties">
                <p>We use data from:</p>
                <ul className="list-disc list-inside mt-2 space-y-1 text-lb-text">
                  <li>
                    <a href="https://letterboxd.com/privacy/" target="_blank" rel="noopener noreferrer" className="text-lb-green hover:underline">
                      Letterboxd
                    </a> - for your film data
                  </li>
                  <li>
                    <a href="https://www.themoviedb.org/privacy-policy" target="_blank" rel="noopener noreferrer" className="text-lb-green hover:underline">
                      TMDb
                    </a> - for film metadata
                  </li>
                </ul>
              </Section>

              <Section title="Contact">
                <p>
                  Questions? Visit the <Link href="/about" className="text-lb-green hover:underline">About page</Link>.
                </p>
              </Section>

              <div className="mt-8 p-4 rounded-lg bg-lb-border/30 border border-lb-border">
                <p className="text-lb-text text-sm">
                  <strong className="text-lb-text-light">Disclaimer:</strong> Obscuriboxd is not affiliated with Letterboxd or TMDb.
                </p>
              </div>
            </div>
          </motion.div>
        </div>
      </main>

      {/* Footer */}
      <footer className="py-4 px-6 border-t border-lb-border/50">
        <div className="max-w-3xl mx-auto flex items-center justify-between text-xs text-lb-text">
          <span>Data from Letterboxd & TMDb</span>
          <div className="flex gap-4">
            <Link href="/about" className="hover:text-lb-green transition-colors">About</Link>
            <Link href="/privacy" className="text-lb-green">Privacy</Link>
          </div>
        </div>
      </footer>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="stat-card rounded-xl p-5">
      <h2 className="font-display text-lg text-lb-white mb-3">{title}</h2>
      <div className="text-lb-text text-sm leading-relaxed">{children}</div>
    </div>
  )
}
