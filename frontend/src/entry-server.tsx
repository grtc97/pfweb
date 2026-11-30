/**
 * Server entry used only at build time (see scripts/prerender.mjs): renders a
 * route to static HTML with the same component tree as src/main.tsx, so the
 * browser can hydrate it without mismatches.
 */

import React from 'react'
import { renderToString } from 'react-dom/server'
import { StaticRouter } from 'react-router-dom/server'

import App from './App'
import { ErrorBoundary } from './components/ErrorBoundary'

export { buildPageHtml, outputFileFor, PRERENDER_ROUTES } from './prerender/pageHead'

export function render(url: string): string {
    return renderToString(
        <React.StrictMode>
            <StaticRouter location={url}>
                <ErrorBoundary>
                    <App />
                </ErrorBoundary>
            </StaticRouter>
        </React.StrictMode>,
    )
}
