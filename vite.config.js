import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  root: 'frontend',
  base: '/',
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:22360',
      '/exports': 'http://127.0.0.1:22360',
    },
  },
  build: {
    outDir: '../src/subtitlor9000/static',
    emptyOutDir: true,
  },
});
