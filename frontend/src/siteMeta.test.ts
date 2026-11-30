import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

import { NAV_LINKS } from './App'
import { PAGE_TITLE } from './content/home'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const SITE_URL = 'https://ganeshr.vercel.app'
const read = (path: string) => readFileSync(resolve(ROOT, path), 'utf-8')

function metaContent(html: string, attr: 'name' | 'property', key: string): string | null {
    const match = html.match(new RegExp(`<meta\\s+${attr}="${key}"\\s+content="([^"]*)"`))
    return match ? match[1].replace(/&amp;/g, '&') : null
}

describe('index.html meta tags', () => {
    const html = read('index.html')

    it('uses the Home page title in <title>, og:title and twitter:title', () => {
        const title = html.match(/<title>([^<]*)<\/title>/)![1].replace(/&amp;/g, '&')
        expect(title).toBe(PAGE_TITLE)
        expect(metaContent(html, 'property', 'og:title')).toBe(PAGE_TITLE)
        expect(metaContent(html, 'name', 'twitter:title')).toBe(PAGE_TITLE)
    })

    it('describes the current positioning (Pune, full-time) without freelance or remote', () => {
        for (const [attr, key] of [
            ['name', 'description'],
            ['property', 'og:description'],
            ['name', 'twitter:description'],
        ] as const) {
            const content = metaContent(html, attr, key)!
            expect(content).toMatch(/Pune/)
            expect(content).toMatch(/full-time/)
            expect(content).not.toMatch(/freelanc|remote/i)
            expect(content.length).toBeLessThanOrEqual(200)
        }
    })

    it('has large-image social previews with absolute image URLs and the favicon', () => {
        expect(metaContent(html, 'name', 'twitter:card')).toBe('summary_large_image')
        expect(metaContent(html, 'property', 'og:image')).toBe(`${SITE_URL}/og-image.png`)
        expect(metaContent(html, 'name', 'twitter:image')).toBe(`${SITE_URL}/og-image.png`)
        expect(metaContent(html, 'property', 'og:url')).toBe(`${SITE_URL}/`)
        expect(html).toContain('<link rel="icon" type="image/svg+xml" href="/favicon.svg" />')
    })
})

describe('public site files', () => {
    it('ships a GR favicon in the site teal', () => {
        const svg = read('public/favicon.svg')
        expect(svg).toContain('>GR</text>')
        expect(svg).toContain('#00627b')
    })

    it('robots.txt allows crawling and points to the sitemap', () => {
        const robots = read('public/robots.txt')
        expect(robots).toMatch(/User-agent: \*/)
        expect(robots).toMatch(/Allow: \//)
        expect(robots).toContain(`Sitemap: ${SITE_URL}/sitemap.xml`)
    })

    it('sitemap.xml lists exactly the pages in the nav', () => {
        const sitemap = read('public/sitemap.xml')
        const locs = [...sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)].map((match) => match[1])
        const expected = NAV_LINKS.map((link) => (link.to === '/' ? `${SITE_URL}/` : `${SITE_URL}${link.to}`))
        expect(locs).toEqual(expected)
        expect(sitemap).not.toContain('/blog')
    })
})
