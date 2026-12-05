import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
  define: { 'process.env': {} },
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            // React stays with the entry so the wallet chunk never drags it along.
            { name: 'react', test: /node_modules[\/](react|react-dom|scheduler)[\/]/, priority: 30 },
            // Wallet adapter + web3.js and their crypto deps: a separate, cacheable chunk loaded in parallel with the app.
            {
              name: 'solana',
              test: /node_modules[\/](@solana|@wallet-standard|@noble|@solana-mobile|bn\.js|bs58|base-x|borsh|buffer|superstruct|rpc-websockets|jayson|eventemitter3|text-encoding-utf-8|fast-stable-stringify|node-fetch|bigint-buffer|agentkeepalive|humanize-ms|js-sha3|ieee754|base64-js|uuid|ws|@babel[\/]runtime)[\/]/,
              priority: 20,
            },
          ],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:8000', '/mcp': 'http://127.0.0.1:8000' },
  },
})
