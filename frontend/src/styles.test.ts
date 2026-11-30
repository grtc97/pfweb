import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

import { BUTTON_CLASS } from './components/common/buttonStyles'

const CSS = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), 'styles.css'), 'utf-8')

/** The declarations of the first top-level rule with exactly this selector. */
function ruleFor(selector: string): string {
    const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    const match = CSS.match(new RegExp(`(?:^|\\n)${escaped}\\s*\\{([^}]*)\\}`))
    if (!match) {
        throw new Error(`No CSS rule for ${selector}`)
    }
    return match[1]
}

/** The "Ask my AI assistant" invite's colours, reused by boxes and buttons. */
const INVITE_FILL = 'background: var(--accent-soft-bg)'
const INVITE_BORDER = 'border: 1px solid var(--accent-soft)'

describe('colour scheme', () => {
    it('gives the AI-assistant invite its light-blue fill, soft border and dark-teal text', () => {
        const invite = ruleFor('.home-chat-invite')

        expect(invite).toContain(INVITE_FILL)
        expect(invite).toContain(INVITE_BORDER)
        expect(invite).toContain('color: var(--accent-strong)')
    })

    it('styles the active nav link (e.g. Home on the home page) exactly like the others', () => {
        expect(CSS).not.toMatch(/\.site-nav-link-active\s*\{/)
        expect(ruleFor('.site-nav-link:hover')).toContain('background: var(--accent-soft-bg)')
    })

    it.each(['.home-cta', '.contact-form'])('fills the %s box like the AI-assistant invite', (selector) => {
        const rule = ruleFor(selector)

        expect(rule).toContain(INVITE_FILL)
        expect(rule).toContain(INVITE_BORDER)
    })

    it('gives every link button the invite colours, with a darker border on hover', () => {
        expect(BUTTON_CLASS.split(' ')).toContain('home-button-secondary')
        const button = ruleFor('.home-button-secondary')

        expect(button).toContain('background: var(--accent-soft-bg)')
        expect(button).toContain('border-color: var(--accent-soft)')
        expect(button).toContain('color: var(--accent-strong)')
        expect(ruleFor('.home-button:hover')).toContain('border-color: var(--accent)')
    })

    it('fills placeholder buttons such as "Email (To do)" the same way, with a dashed border', () => {
        const todo = ruleFor('.home-button.home-todo')

        expect(todo).toContain('background: var(--accent-soft-bg)')
        expect(todo).toContain('border: 1px dashed var(--accent)')
    })
})
