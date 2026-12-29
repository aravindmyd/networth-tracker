import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { initInstallPrompt } from './installPrompt';
import { initTheme } from './theme';
import './styles.css';
import './theme.css';

initTheme();
initInstallPrompt();

const container = document.getElementById('root');
if (!container) throw new Error('Root element not found');

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// Register the production service worker only (Vite dev keeps HMR/module requests untouched).
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    const baseUrl = new URL(import.meta.env.BASE_URL, window.location.origin);
    const scope = baseUrl.href.endsWith('/') ? baseUrl.href : `${baseUrl.href}/`;
    const swUrl = new URL('sw.js', scope);
    navigator.serviceWorker
      .register(swUrl.href, { scope, updateViaCache: 'none' })
      .catch((error) => console.warn('Could not register service worker', error));
  });
}
