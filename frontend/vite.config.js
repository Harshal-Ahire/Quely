import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { loaderCss } from './src/components/loaderAnimation.js';

// Writes the loader keyframes into index.html, so the first screen (before any script runs)
// plays exactly the same animation as the loader inside the app.
const inlineLoader = () => ({
  name: 'inline-quely-loader',
  transformIndexHtml: () => [
    { tag: 'style', attrs: { id: 'qload-css' }, children: loaderCss(), injectTo: 'head' },
  ],
});

export default defineConfig({
  plugins: [react(), inlineLoader()],
  server: { proxy: { '/api': 'http://localhost:8000' } },
});
