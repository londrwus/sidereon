import { useEffect, useState } from 'react'
import { BOOT_STEPS, bootFraction, useBoot } from '../bootProgress'

const LEAVE_MS = 220

// Same markup and classes as the static copy in index.html (styles live there too), so React taking over the
// first paint changes nothing on screen. Nothing loops: the bar and the steps only change when real work finishes.
// The app renders behind it from the start; the frosted layer lifts once everything is in.
export function BootScreen() {
  const open = useBoot((s) => s.open)
  const done = useBoot((s) => s.done)
  const pct = useBoot((s) => Math.round(bootFraction(s) * 100))
  const [gone, setGone] = useState(false)

  useEffect(() => {
    if (open) return
    const t = setTimeout(() => setGone(true), window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : LEAVE_MS)
    return () => clearTimeout(t)
  }, [open])

  if (gone) return null
  return (
    <div className={open ? 'boot' : 'boot is-leaving'} aria-busy={open}>
      <div className="boot-c">
        <div className="boot-logo">
          <svg viewBox="0 0 28 28" aria-hidden>
            <path d="M12 0h4v8h-4zM8 8h12v4H8zM0 12h28v4H0zM8 16h12v4H8zM12 20h4v8h-4z" fill="currentColor" />
          </svg>
          <span>Sidereon</span>
        </div>
        <div className="boot-track" role="progressbar" aria-label="Loading Sidereon" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
          <i style={{ width: `${pct}%` }} />
        </div>
        <ul className="boot-steps">
          {BOOT_STEPS.map(({ key, label }) => (
            <li key={key} className={done[key] ? 'is-done' : undefined}>
              <svg viewBox="0 0 12 12" aria-hidden>
                {done[key] ? <path d="M2 6.2 4.8 9 10 3" fill="none" stroke="currentColor" strokeWidth="1.5" /> : <circle cx="6" cy="6" r="1.5" fill="currentColor" />}
              </svg>
              {label}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
