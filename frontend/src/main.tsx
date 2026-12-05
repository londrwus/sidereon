import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { IconContext } from '@phosphor-icons/react'
import './index.css'
import App from './App.tsx'

// Tailwind size-* classes override the 1em default.
const iconDefaults = { size: '1em', weight: 'regular', mirrored: false } as const

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <IconContext.Provider value={iconDefaults}>
      <App />
    </IconContext.Provider>
  </StrictMode>,
)
