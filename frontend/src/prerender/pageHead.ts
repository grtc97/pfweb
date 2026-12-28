/**
 * Per-page <head> values for pre-rendered HTML, and the helpers that write
 * them (plus the rendered page) into the built index.html template.
 *
 * Titles reuse the same constants the pages set at runtime, so the pre-rendered
 * <title> and the one set after load always match.
 */

import { PAGE_TITLE } from '../content/home'
import { CONTACT_PAGE, EXPERIENCE_PAGE, PROJECTS_PAGE } from '../content/pages'

export const SITE_URL = 'https://ganeshr.vercel.app'

export type PageHead = {
    title: string
    description: string
}

/** Every pre-rendered route, with its own title and description. */
export const PAGE_HEADS: Record<string, PageHead> = {
    '/': {
        title: PAGE_TITLE,
        description:
            'Ganesh R is a Senior AI Engineer and Data Scientist in Pune, India, building production Generative AI systems: RAG chatbots, AI agents and ML models. Open to full-time roles.',
    },
    '/experience': {
        title: EXPERIENCE_PAGE.title,
        description:
            'Experience of Ganesh R, Senior AI Engineer and Data Scientist in Pune: multi-agent RAG systems, LLM cost optimization, JetSynthesys (Amazon AI Awards 2021), skills and education.',
    },
    '/projects': {
        title: PROJECTS_PAGE.title,
        description:
            "Projects by Ganesh R: BriefDesk (a multi-agent legal RAG system), a zero-token-architecture finance chatbot, Wakau's recommendation system, and this portfolio's AI assistant.",
    },
    '/contact': {
        title: CONTACT_PAGE.title,
        description:
            'Contact Ganesh R, Senior AI Engineer and Data Scientist in Pune, India, about full-time roles in Generative AI and Data Science.',
    },
}

export const PRERENDER_ROUTES = Object.keys(PAGE_HEADS)

/** Escape text for use inside an HTML attribute or element. */
export function escapeHtml(value: string): string {
    return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}

/** "/" -> "index.html", "/experience" -> "experience.html" (served at /experience). */
export function outputFileFor(route: string): string {
    return route === '/' ? 'index.html' : `${route.replace(/^\//, '')}.html`
}

function setMeta(html: string, attr: 'name' | 'property', key: string, value: string): string {
    // Tolerates line breaks between attributes (index.html is Prettier-formatted).
    const pattern = new RegExp(`(<meta\\s+${attr}="${key}"\\s+content=")[^"]*(")`)
    if (!pattern.test(html)) {
        throw new Error(`index.html is missing <meta ${attr}="${key}">`)
    }
    return html.replace(pattern, `$1${escapeHtml(value)}$2`)
}

/**
 * Fill the built index.html template with one page: its rendered markup inside
 * <div id="root">, and its own title, description, Open Graph and Twitter tags.
 * Throws if the template is missing anything, so a broken build fails loudly.
 */
export function buildPageHtml(template: string, route: string, appHtml: string): string {
    const head = PAGE_HEADS[route]
    if (!head) {
        throw new Error(`No PAGE_HEADS entry for route ${route}`)
    }
    if (!template.includes('<div id="root"></div>')) {
        throw new Error('index.html template has no empty <div id="root"></div>')
    }

    const url = route === '/' ? `${SITE_URL}/` : `${SITE_URL}${route}`
    let html = template.replace(/<title>[^<]*<\/title>/, `<title>${escapeHtml(head.title)}</title>`)
    html = setMeta(html, 'name', 'description', head.description)
    html = setMeta(html, 'property', 'og:title', head.title)
    html = setMeta(html, 'property', 'og:description', head.description)
    html = setMeta(html, 'property', 'og:url', url)
    html = setMeta(html, 'name', 'twitter:title', head.title)
    html = setMeta(html, 'name', 'twitter:description', head.description)
    return html.replace('<div id="root"></div>', `<div id="root">${appHtml}</div>`)
}
