import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The dev server and `vite preview` proxy the REST API and the MCP endpoint to FastAPI.
const proxy = {
  '/api': { target: 'http://localhost:8000', changeOrigin: true },
  '/mcp': { target: 'http://localhost:8000', changeOrigin: true },
};

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy,
  },
  preview: {
    port: 4173,
    proxy,
  },
});
