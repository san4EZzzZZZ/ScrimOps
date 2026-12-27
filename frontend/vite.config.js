import { defineConfig } from 'vite';
export default defineConfig({ server: { watch: { usePolling: true, interval: 500 }, proxy: { '/api': { target: process.env.API_PROXY_TARGET || 'http://localhost:8000', changeOrigin: true } } } });
