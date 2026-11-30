import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { ErrorBoundary } from './components/ErrorBoundary'
import './styles.css'

const container = document.getElementById('root') as HTMLElement
const app = (
    <React.StrictMode>
        <BrowserRouter>
            <ErrorBoundary>
                <App />
            </ErrorBoundary>
        </BrowserRouter>
    </React.StrictMode>
)

// Production pages arrive pre-rendered (scripts/prerender.mjs): attach to the
// existing HTML instead of re-creating it. In dev, and on the app-shell
// fallback, the root is empty, so render from scratch.
if (container.hasChildNodes()) {
    ReactDOM.hydrateRoot(container, app)
} else {
    ReactDOM.createRoot(container).render(app)
}
