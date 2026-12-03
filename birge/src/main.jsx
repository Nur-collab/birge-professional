import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import './i18n' // Инициализация i18next
import App from './App.jsx'
import ErrorBoundary from './components/ErrorBoundary.jsx'
import { initSentry } from './sentry'
import { stripLegacyTokenFromUrl } from './utils/api'
import { isNativeApp } from './utils/platform'
import './index.css'

// Remove the old credential-bearing URL before React or Sentry can read it.
stripLegacyTokenFromUrl()
initSentry()

// Do not force-reload active tabs mid-ride when a new Service Worker installs;
// the waiting worker activates cleanly on the next navigation or reload.
if (!isNativeApp() && 'serviceWorker' in navigator && navigator.serviceWorker?.addEventListener) {
    navigator.serviceWorker.ready.catch(() => {});
}

ReactDOM.createRoot(document.getElementById('root')).render(
    <React.StrictMode>
        <BrowserRouter>
            <ErrorBoundary>
                <App />
            </ErrorBoundary>
        </BrowserRouter>
    </React.StrictMode>,
)
