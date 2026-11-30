import { afterEach, describe, expect, it, vi } from 'vitest'

import { PRERENDER_ROUTES, render } from './entry-server'

describe('server render (used for pre-rendering)', () => {
    it.each([
        ['/', ['Ganesh R', 'What I bring', 'Featured projects']],
        ['/experience', ['Ganesh R', 'Independent AI Engineer &amp; Data Scientist', 'Earlier roles', 'Education']],
        ['/projects', ['Zero Token Architecture Finance Chatbot', 'Wakau Recommendation System']],
        ['/contact', ['Let&#x27;s Connect', 'Send Message']],
    ])('renders %s with its real content and a single h1', (route, expected) => {
        const html = render(route)

        for (const text of expected) {
            expect(html).toContain(text)
        }
        expect(html.match(/<h1/g)).toHaveLength(1)
        expect(html).not.toMatch(/Loading/)
    })

    it('pre-renders every nav page', () => {
        expect(PRERENDER_ROUTES).toEqual(['/', '/experience', '/projects', '/contact'])
    })

    afterEach(() => {
        vi.unstubAllEnvs()
    })

    it('hides TODO placeholders, as in the production build', () => {
        // Tests run in dev mode (placeholders shown); the real build is production.
        vi.stubEnv('DEV', false)
        for (const route of PRERENDER_ROUTES) {
            expect(render(route)).not.toMatch(/TODO/)
        }
    })
})
