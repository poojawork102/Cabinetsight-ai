import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Built files go to /static so they never clash with the API or the sample-data /assets folder.
export default defineConfig({
  plugins: [react()],
  build: { outDir: 'dist', assetsDir: 'static', sourcemap: false },
  server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8000' } },
});
