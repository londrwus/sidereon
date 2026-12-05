import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { IconContext } from '@phosphor-icons/react'
import './index.css'
import App from './App.tsx'
import { routeReady } from './routeLoaders'

// Tailwind size-* classes override the 1em default.
const iconDefaults = { size: '1em', weight: 'regular', mirrored: false } as const

// The route's chunks are modulepreloaded by index.html, so this wait is short; it lets the first commit show real
// content instead of a blank Suspense fallback. Capped so a slow link still mounts (and shows a fallback) soon.
const READY_CAP_MS = 2500

void Promise.race([routeReady(window.location.pathname), new Promise((r) => setTimeout(r, READY_CAP_MS))]).then(() =>
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <IconContext.Provider value={iconDefaults}>
        <App />
      </IconContext.Provider>
    </StrictMode>,
  ),
)
