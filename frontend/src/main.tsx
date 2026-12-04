import React from 'react'
import ReactDOM from 'react-dom/client'
import { App } from './App'
import { getBasePath, withBasePath } from './lib/basePath'
import './index.css'

// Ajusta links de favicon quando executado sob subpath (ex.: /mockbird ou /mockbrid)
if (getBasePath()) {
  document
    .querySelectorAll<HTMLLinkElement>('link[rel="icon"], link[rel="shortcut icon"], link[rel="apple-touch-icon"]')
    .forEach((link) => {
      const href = link.getAttribute('href');
      if (href && href.startsWith('/')) {
        link.setAttribute('href', withBasePath(href));
      }
    });
}

// Interceptor global para anexar subpath (quando em proxy reverso) e X-CSRF-Token em mutações
const originalFetch = window.fetch;
window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
  if (typeof input === 'string' && input.startsWith('/') && !input.startsWith('//')) {
    input = withBasePath(input);
  }
  const method = (init?.method || 'GET').toUpperCase();
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    const csrfMatch = document.cookie.match(/(^|;\s*)mockbird_csrf=([^;]+)/);
    if (csrfMatch && csrfMatch[2]) {
      const headers = new Headers(init?.headers || {});
      if (!headers.has('X-CSRF-Token')) {
        headers.set('X-CSRF-Token', csrfMatch[2]);
      }
      init = { ...init, headers };
    }
  }
  return originalFetch(input, init);
};

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)

