/**
 * Build step 3 of 3 (see "build" in package.json): pre-render every page.
 *
 * Reads the client build's dist/index.html as a template, renders each route
 * with the server bundle (dist-ssr/entry-server.js), and writes one HTML file
 * per page: dist/index.html, dist/experience.html, dist/projects.html,
 * dist/contact.html. Each has the page's real content and its own title and
 * description, so search engines, link previews and AI tools see full text
 * without running JavaScript. The untouched template is kept as
 * dist/app-shell.html for any other URL (see vercel.json).
 */

import { readFile, rm, writeFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const DIST = resolve(ROOT, 'dist')
const SSR_DIR = resolve(ROOT, 'dist-ssr')

function log(message) {
    console.log(`[prerender] ${message}`)
}

async function main() {
    const template = await readFile(resolve(DIST, 'index.html'), 'utf-8')
    const server = await import(pathToFileURL(resolve(SSR_DIR, 'entry-server.js')).href)

    await writeFile(resolve(DIST, 'app-shell.html'), template)
    log('wrote app-shell.html (fallback for other URLs)')

    for (const route of server.PRERENDER_ROUTES) {
        const appHtml = server.render(route)
        if (!appHtml.includes('<h1')) {
            throw new Error(`Route ${route} rendered without an <h1>; refusing to write an empty page`)
        }
        const html = server.buildPageHtml(template, route, appHtml)
        const file = server.outputFileFor(route)
        await writeFile(resolve(DIST, file), html)
        log(`wrote ${file} for ${route} (${Math.round(html.length / 1024)} KB)`)
    }

    await rm(SSR_DIR, { recursive: true, force: true })
    log('done')
}

main().catch((error) => {
    console.error('[prerender] failed:', error)
    process.exit(1)
})
