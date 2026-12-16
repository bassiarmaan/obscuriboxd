'use client'

import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react'
import { useIsPresent } from 'framer-motion'
import type { AnalysisResult } from '@/app/page'
import { waitForProfile } from '@/lib/profile-wait'

type Props = {
  username: string
  onResult: (result: AnalysisResult) => void
}

const ProfileWait = forwardRef<{ cancel: () => void }, Props>(function ProfileWait({ username, onResult }, ref) {
  const session = useRef<AbortController | null>(null)
  const present = useIsPresent()
  const [status, setStatus] = useState<'idle' | 'checking' | 'waiting' | 'stopped'>('idle')
  const active = status === 'checking' || status === 'waiting'

  function cancel() {
    session.current?.abort()
    setStatus('idle')
  }
  useImperativeHandle(ref, () => ({ cancel }))
  useEffect(() => () => session.current?.abort(), [username, present])

  async function start() {
    const controller = new AbortController()
    session.current = controller
    setStatus('checking')
    const result = await waitForProfile(username, controller.signal, () => setStatus('waiting'))
    if (controller.signal.aborted) return
    if (!result) {
      setStatus('stopped')
      return
    }
    onResult(result)
    window.scrollTo(0, 0)
  }

  return (
    <div className="mt-3 text-sm text-lb-text">
      <p>Keep this tab open for up to 30 minutes. We’ll check for @{username} only while this tab is visible and online.</p>
      <p role="status">
        {status === 'checking' && 'Checking for the full profile…'}
        {status === 'waiting' && 'Waiting for the full profile.'}
        {status === 'stopped' && 'The full profile was unavailable. Checks stopped. Retry manually or import your history.'}
      </p>
      {status !== 'stopped' && (
        <button type="button" disabled={!present} onClick={active ? cancel : start}
          className="mt-2 font-semibold text-lb-green hover:underline">
          {active ? 'Cancel wait' : 'Wait for full profile'}
        </button>
      )}
    </div>
  )
})

export default ProfileWait
