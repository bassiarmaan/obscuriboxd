'use client'

import { motion } from 'framer-motion'
import { useEffect, useState } from 'react'

export default function LoadingState({ isComplete = false }: { isComplete?: boolean }) {
  const [seconds, setSeconds] = useState(0)

  useEffect(() => {
    const start = Date.now()
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 1000)
    return () => clearInterval(timer)
  }, [])

  return (
    <div className="flex flex-col items-center justify-center py-20 px-4">
      {/* Film Reel Animation */}
      <div className="relative w-48 h-48 mb-10">
        {/* Outer reel */}
        <motion.div
          className="absolute inset-0 rounded-full border-4 border-lb-border"
          animate={{ rotate: 360 }}
          transition={{ duration: 3, repeat: Infinity, ease: 'linear' }}
        >
          {/* Sprocket holes */}
          {[...Array(8)].map((_, i) => (
            <div
              key={i}
              className="absolute w-4 h-4 bg-lb-darker rounded-full border-2 border-lb-border"
              style={{
                top: '50%',
                left: '50%',
                transform: `rotate(${i * 45}deg) translateY(-88px) translate(-50%, -50%)`,
              }}
            />
          ))}
        </motion.div>

        {/* Inner reel spinning opposite */}
        <motion.div
          className="absolute inset-8 rounded-full border-4 border-lb-border"
          animate={{ rotate: -360 }}
          transition={{ duration: 2, repeat: Infinity, ease: 'linear' }}
        >
          {[...Array(6)].map((_, i) => (
            <div
              key={i}
              className="absolute w-3 h-3 bg-lb-darker rounded-full border-2 border-lb-border"
              style={{
                top: '50%',
                left: '50%',
                transform: `rotate(${i * 60}deg) translateY(-56px) translate(-50%, -50%)`,
              }}
            />
          ))}
        </motion.div>

        {/* Center hub */}
        <div className="absolute inset-0 flex items-center justify-center">
          <motion.div
            className="w-20 h-20 rounded-full bg-lb-card border-4 border-lb-border flex items-center justify-center"
            animate={{ rotate: 360 }}
            transition={{ duration: 4, repeat: Infinity, ease: 'linear' }}
          >
            <div className="w-8 h-8 rounded-full bg-lb-darker border-2 border-lb-border" />
          </motion.div>
        </div>

        {/* Film strip feeding through */}
        <div className="absolute -right-4 top-1/2 -translate-y-1/2 overflow-hidden h-12 w-32">
          <motion.div
            className="flex gap-1"
            animate={{ x: [0, -80] }}
            transition={{ duration: 0.8, repeat: Infinity, ease: 'linear' }}
          >
            {[...Array(12)].map((_, i) => (
              <div key={i} className="flex-shrink-0 w-8 h-12 bg-lb-card border border-lb-border rounded-sm relative">
                <div className="absolute top-1 left-1 w-1.5 h-1.5 rounded-full bg-lb-border" />
                <div className="absolute bottom-1 left-1 w-1.5 h-1.5 rounded-full bg-lb-border" />
                <div className="absolute top-1 right-1 w-1.5 h-1.5 rounded-full bg-lb-border" />
                <div className="absolute bottom-1 right-1 w-1.5 h-1.5 rounded-full bg-lb-border" />
              </div>
            ))}
          </motion.div>
        </div>

        {/* Glowing progress ring */}
        <svg className="absolute inset-0 w-full h-full -rotate-90">
          <circle
            cx="96"
            cy="96"
            r="92"
            fill="none"
            stroke="#2C3440"
            strokeWidth="2"
          />
          <motion.circle
            cx="96"
            cy="96"
            r="92"
            fill="none"
            stroke="url(#progressGradient)"
            strokeWidth="3"
            strokeLinecap="round"
            strokeDasharray={isComplete ? '578 0' : '174 404'}
            initial={{ strokeDashoffset: 578 }}
            animate={{ strokeDashoffset: 0 }}
            transition={{ duration: 2, repeat: Infinity, ease: 'linear' }}
            style={{ filter: 'drop-shadow(0 0 6px rgba(0, 224, 84, 0.5))' }}
          />
          <defs>
            <linearGradient id="progressGradient" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#FF8000" />
              <stop offset="50%" stopColor="#00E054" />
              <stop offset="100%" stopColor="#40BCF4" />
            </linearGradient>
          </defs>
        </svg>
      </div>

      <div className="text-4xl font-bold text-lb-white font-mono mb-4">
        {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}
      </div>
      <p role="status" className="text-lb-text text-center">
        {isComplete ? 'Analysis complete' : seconds >= 15
          ? 'Still waiting for your results. Large profiles can take a few minutes.'
          : 'Looking up your public Letterboxd profile…'}
      </p>
    </div>
  )
}
