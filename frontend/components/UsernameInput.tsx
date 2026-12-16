'use client'

import { useState } from 'react'
import { normalizeUsername } from '@/lib/username'
import { motion } from 'framer-motion'

type Props = {
  onSubmit: (username: string) => void
  disabled?: boolean
}

export default function UsernameInput({ onSubmit, disabled }: Props) {
  const [username, setUsername] = useState('')
  const [invalid, setInvalid] = useState(false)
  const [isFocused, setIsFocused] = useState(false)

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const handle = normalizeUsername(username)
    setInvalid(!handle)
    if (handle) onSubmit(handle)
  }

  return (
    <form onSubmit={handleSubmit} className="relative">
      <div className="relative">
        {/* Main container */}
        <div className={`flex items-center bg-lb-card rounded-lg border transition-all duration-200 ${
          isFocused ? 'border-lb-green shadow-glow-green' : 'border-lb-border'
        }`}>
          {/* Letterboxd-style prefix */}
          <div className="pl-4 pr-3 py-3 flex items-center gap-2 border-r border-lb-border">
            <div className="flex gap-0.5">
              <div className="w-1.5 h-3 rounded-sm bg-lb-orange" />
              <div className="w-1.5 h-3 rounded-sm bg-lb-green" />
              <div className="w-1.5 h-3 rounded-sm bg-lb-blue" />
            </div>
            <span className="text-lb-text text-sm hidden sm:block">letterboxd.com/</span>
          </div>
          
          {/* Input field */}
          <input
            type="text"
            value={username}
            onChange={(e) => {
              setUsername(e.target.value)
              setInvalid(false)
            }}
            aria-label="Letterboxd username or profile link"
            aria-invalid={invalid}
            onFocus={() => setIsFocused(true)}
            onBlur={() => setIsFocused(false)}
            placeholder="username"
            disabled={disabled}
            className="min-w-0 flex-1 px-4 py-3 bg-transparent text-lb-white placeholder:text-lb-text/50 focus:outline-none disabled:opacity-50 font-body"
            autoComplete="off"
            spellCheck="false"
          />
          
          {/* Submit button */}
          <div className="pr-2">
            <motion.button
              type="submit"
              disabled={disabled || !username.trim()}
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.98 }}
              className="px-5 py-2 bg-lb-green text-lb-darker font-semibold text-sm rounded-md disabled:opacity-40 disabled:cursor-not-allowed hover:bg-[#00FF5E] transition-colors"
            >
              GO
            </motion.button>
          </div>
        </div>
      </div>
      
      {invalid && (
        <p role="alert" className="mt-3 text-sm text-red-400">
          Enter a username like @armbot or a profile link like letterboxd.com/armbot/.
        </p>
      )}
      <p className="mt-3 text-lb-text text-xs text-center">
        For public profiles, the site operator’s Mac may process your username.
        No login or files required.
      </p>
    </form>
  )
}
