import { readFileSync } from 'node:fs';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const pkg = JSON.parse(
  readFileSync(new URL('./package.json', import.meta.url), 'utf8'),
) as { version: string };

// The dev server and `vite preview` proxy the REST API and the MCP endpoint to FastAPI.
const proxy = {
  '/api': { target: 'http://localhost:8000', changeOrigin: true },
  '/mcp': { target: 'http://localhost:8000', changeOrigin: true },
};

export default defineConfig({
  plugins: [react()],
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
  server: {
    port: 5173,
    proxy,
  },
  preview: {
    port: 4173,
    proxy,
  },
});
