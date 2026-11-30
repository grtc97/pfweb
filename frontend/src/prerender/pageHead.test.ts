import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

import { NAV_LINKS } from '../App'
import { PAGE_HEADS, PRERENDER_ROUTES, buildPageHtml, escapeHtml, outputFileFor } from './pageHead'

const TEMPLATE = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../../index.html'), 'utf-8')

describe('pre-render page heads', () => {
    it('covers exactly the pages in the nav', () => {
        expect(PRERENDER_ROUTES).toEqual(NAV_LINKS.map((link) => link.to))
    })

    it('gives every page a title and a short, on-message description', () => {
        for (const head of Object.values(PAGE_HEADS)) {
            expect(head.title).toMatch(/Ganesh R/)
            expect(head.description.length).toBeGreaterThan(50)
            expect(head.description.length).toBeLessThanOrEqual(200)
            expect(head.description).not.toMatch(/freelanc|remote/i)
        }
    })

    it('maps routes to output files', () => {
        expect(outputFileFor('/')).toBe('index.html')
        expect(outputFileFor('/experience')).toBe('experience.html')
    })

    it('escapes HTML special characters', () => {
        expect(escapeHtml('A & B <c> "d"')).toBe('A &amp; B &lt;c&gt; &quot;d&quot;')
    })
})

describe('buildPageHtml', () => {
    it('writes the page markup and its own title, description, og and twitter tags', () => {
        // Collapse whitespace: index.html may split a tag's attributes across lines.
        const html = buildPageHtml(TEMPLATE, '/projects', '<main><h1>Ganesh R</h1></main>').replace(/\s+/g, ' ')
        const head = PAGE_HEADS['/projects']

        expect(html).toContain('<div id="root"><main><h1>Ganesh R</h1></main></div>')
        expect(html).toContain(`<title>${escapeHtml(head.title)}</title>`)
        expect(html).toContain(`<meta name="description" content="${escapeHtml(head.description)}"`)
        expect(html).toContain(`<meta property="og:description" content="${escapeHtml(head.description)}"`)
        expect(html).toContain('<meta property="og:url" content="https://ganeshr.vercel.app/projects"')
        expect(html).toContain(`<meta name="twitter:title" content="${escapeHtml(head.title)}"`)
        // The shared image and favicon tags are kept.
        expect(html).toContain('og-image.png')
        expect(html).toContain('favicon.svg')
    })

    it('fails loudly on an unknown route or a template without an empty root', () => {
        expect(() => buildPageHtml(TEMPLATE, '/nope', '<h1>x</h1>')).toThrow(/No PAGE_HEADS/)
        expect(() => buildPageHtml('<html></html>', '/', '<h1>x</h1>')).toThrow(/root/)
    })
})
