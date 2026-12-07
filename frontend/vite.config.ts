import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

type Chunk = { type: 'chunk'; fileName: string; facadeModuleId: string | null; imports: string[]; viteMetadata?: { importedCss: Set<string> } }

/**
 * Route roots are React.lazy, so their chunks would only be requested after the entry has downloaded and run.
 * This injects a tiny inline script that, from location.pathname, modulepreloads the matching route chunk graph
 * (and its CSS) right away, plus the hero painting on "/", so they load in parallel with the entry.
 */
function routePreload(): Plugin {
  let base = '/'
  return {
    name: 'sidereon-route-preload',
    apply: 'build',
    configResolved(c) {
      base = c.base
    },
    transformIndexHtml: {
      order: 'post',
      handler(_html, ctx) {
        if (!ctx.bundle) return
        let code: string
        try {
          const chunks = Object.values(ctx.bundle).filter((c) => c.type === 'chunk') as unknown as Chunk[]
          const byName = new Map(chunks.map((c) => [c.fileName, c]))
          const entry = ctx.chunk as unknown as Chunk | undefined
          // the entry's own static graph is already modulepreloaded by Vite
          const skip = new Set<string>()
          const walk = (name: string, into: Set<string>) => {
            if (into.has(name) || skip.has(name)) return
            into.add(name)
            for (const dep of byName.get(name)?.imports ?? []) walk(dep, into)
          }
          if (entry) walk(entry.fileName, skip)
          const graph = (suffix: string) => {
            const root = chunks.find((c) => c.facadeModuleId?.replace(/\\/g, '/').endsWith(suffix))
            const js = new Set<string>()
            if (root) walk(root.fileName, js)
            const css = new Set<string>()
            for (const f of js) for (const s of byName.get(f)?.viteMetadata?.importedCss ?? []) css.add(s)
            return { js: [...js].map((f) => base + f), css: [...css].map((f) => base + f) }
          }
          const routes = { app: graph('/src/app/AppRoot.tsx'), land: graph('/src/landing/LandingPage.tsx') }
          // Warm-up manifest for src/app/routes.ts (warmAfterFirstData): each screen/overlay's chunk files minus the
          // app shell graph and the wallet runtime graph (web3.js loads on its own schedule, never as a prefetch).
          const shell = new Set([...routes.app.js, ...routes.app.css])
          const walletGraph = graph('/src/lib/wallet-runtime.tsx')
          for (const f of [...walletGraph.js, ...walletGraph.css]) shell.add(f)
          const warmKeys: Record<string, string> = {
            today: '/src/app/screens/Today.tsx',
            portfolio: '/src/app/screens/Portfolio.tsx',
            future: '/src/app/screens/Future.tsx',
            protect: '/src/app/screens/Protect.tsx',
            explore: '/src/app/screens/Markets.tsx',
            exploreDetail: '/src/app/screens/MarketDetail.tsx',
            ask: '/src/app/screens/Ask.tsx',
            accounts: '/src/app/screens/Accounts.tsx',
            developers: '/src/app/screens/Developers.tsx',
            palette: '/src/app/components/CommandPalette.tsx',
            chat: '/src/app/components/Chat.tsx',
            hedge: '/src/app/components/HedgeTicket.tsx',
          }
          const files: string[] = []
          const index = new Map<string, number>()
          const warm: Record<string, number[]> = {}
          for (const [key, suffix] of Object.entries(warmKeys)) {
            const g = graph(suffix)
            warm[key] = [...g.js, ...g.css]
              .filter((f) => !shell.has(f))
              .map((f) => {
                if (!index.has(f)) index.set(f, files.push(f) - 1)
                return index.get(f)!
              })
          }
          code =
            `window.__sdrnWarm=${JSON.stringify({ f: files, k: warm })};` +
            `(function(){var R=${JSON.stringify(routes)},p=location.pathname,a=p==='${base}app'||p.indexOf('${base}app/')===0,r=a?R.app:R.land,d=document,h=d.head;` +
            `function l(rel,href,as){var e=d.createElement('link');e.rel=rel;e.href=href;if(as)e.as=as;if(as!=='image')e.crossOrigin='';h.appendChild(e);return e}` +
            `r.js.forEach(function(f){l('modulepreload',f)});r.css.forEach(function(f){l('preload',f,'style')});` +
            `if(!a){var i=l('preload','${base}assets/coast.webp','image');i.setAttribute('fetchpriority','high')}})()`
        } catch (e) {
          console.warn(`[route-preload] skipped: ${String(e)}`)
          return
        }
        return [{ tag: 'script', children: code, injectTo: 'head-prepend' }]
      },
    },
  }
}

export default defineConfig({
  plugins: [react(), tailwindcss(), routePreload()],
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
  define: { 'process.env': {} },
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            // React stays with the entry so the wallet chunk never drags it along.
            { name: 'react', test: /node_modules[\/](react|react-dom|scheduler)[\/]/, priority: 30 },
            // Small utilities that both recharts and the wallet stack depend on. Groups capture their modules'
            // dependencies recursively, so these must be claimed first (highest priority): otherwise the solana
            // group takes eventemitter3 via rpc-websockets and every recharts chunk imports the 424 KB wallet chunk.
            { name: 'vendor-shared', test: /node_modules[\/](eventemitter3|uuid|@babel[\/]runtime)[\/]/, priority: 40 },
            // Wallet adapter + web3.js and their crypto deps only (only reached through dynamic imports).
            {
              name: 'solana',
              test: /node_modules[\/](@solana|@wallet-standard|@noble|@solana-mobile|bn\.js|bs58|base-x|borsh|buffer|superstruct|rpc-websockets|jayson|text-encoding-utf-8|fast-stable-stringify|node-fetch|bigint-buffer|agentkeepalive|humanize-ms|js-sha3|ieee754|base64-js|ws)[\/]/,
              priority: 20,
            },
            // recharts and the modules only it uses (d3 scales/shapes, its redux store).
            {
              name: 'charts',
              test: /node_modules[\/](recharts|d3-[a-z-]+|victory-vendor|internmap|decimal\.js-light|@reduxjs|redux|redux-thunk|reselect|react-redux|immer)[\/]/,
              priority: 20,
            },
            // animation runtime shared by landing and app
            { name: 'motion', test: /node_modules[\/](motion|framer-motion|motion-dom|motion-utils)[\/]/, priority: 20 },
          ],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:8000', '/mcp': 'http://127.0.0.1:8000', '/actions.json': 'http://127.0.0.1:8000' },
  },
})
