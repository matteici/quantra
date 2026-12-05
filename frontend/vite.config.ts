import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import pkg from './package.json'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  // Build-time constant: the web-client (portal) version, sourced from
  // package.json. Surfaced in the About panel so anyone looking at the screen
  // knows exactly which portal build is running. Declared for TS in
  // src/globals.d.ts.
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
  server: {
    port: 5173,
    // Loopback only: the dev server serves the source tree and has had
    // file-read advisories. Run `npm run dev -- --host` to share it on a LAN.
    host: '127.0.0.1',
    watch: {
      ignored: ['**/scripts/.venv/**', '**/node_modules/**', '**/dist/**', '**/tmp/**'],
    },
  },
  preview: {
    host: '127.0.0.1',
  },
  build: {
    outDir: 'dist',
    // No source maps in the production bundle (the source is in this repository).
    sourcemap: false,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['src/test/setup.ts'],
    exclude: ['**/node_modules/**', 'e2e/**'],
  },
})
