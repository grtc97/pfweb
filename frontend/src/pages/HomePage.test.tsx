import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import {
    CHAT_INVITE,
    HIRING_CTA,
    HERO,
    HIGHLIGHTS,
    PAGE_TITLE,
    PROJECTS_LINK,
    SOCIAL_LINKS,
    WHAT_I_BRING,
} from '../content/home'
import { HomePage } from './HomePage'

function renderHome() {
    return render(
        <MemoryRouter>
            <HomePage />
        </MemoryRouter>,
    )
}

describe('HomePage', () => {
    it('renders the hero with a single h1, title, value statement and positioning', () => {
        const { container } = renderHome()

        expect(screen.getByRole('heading', { level: 1, name: HERO.name })).toBeInTheDocument()
        expect(container.querySelectorAll('h1')).toHaveLength(1)
        expect(screen.getByText(HERO.title)).toBeInTheDocument()
        expect(screen.getByText(HERO.valueStatement)).toBeInTheDocument()
        expect(screen.getByText(/Exploring full-time roles in Generative AI and Data Science\./)).toBeInTheDocument()
    })

    it('sets the browser tab title', () => {
        renderHome()

        expect(document.title).toBe(PAGE_TITLE)
    })

    it('links the hero buttons to Experience, Projects and Contact', () => {
        renderHome()
        // "View Experience" also appears in the hiring CTA, so look inside the hero only.
        const hero = within(document.querySelector('.home-hero') as HTMLElement)

        expect(hero.getByRole('link', { name: 'View Experience' })).toHaveAttribute('href', '/experience')
        expect(hero.getByRole('link', { name: 'Explore Projects' })).toHaveAttribute('href', PROJECTS_LINK)
        expect(PROJECTS_LINK).toBe('/projects')
        expect(hero.getByRole('link', { name: "Let's Connect" })).toHaveAttribute('href', '/contact')
    })

    it('has no résumé download or photo (not wanted for now)', () => {
        const { container } = renderHome()

        expect(screen.queryByText(/résumé|resume/i)).not.toBeInTheDocument()
        expect(container.querySelector('img')).toBeNull()
        expect(container.querySelector('a[download]')).toBeNull()
    })

    it('shows LinkedIn and GitHub icon links that open safely in a new tab', () => {
        renderHome()

        const linkedin = screen.getByRole('link', { name: /LinkedIn profile/ })
        const github = screen.getByRole('link', { name: /GitHub profile/ })
        expect(linkedin).toHaveAttribute('href', SOCIAL_LINKS.linkedin)
        expect(github).toHaveAttribute('href', SOCIAL_LINKS.github)
        for (const link of [linkedin, github]) {
            expect(link).toHaveAttribute('target', '_blank')
            expect(link).toHaveAttribute('rel', 'noopener noreferrer')
        }
    })

    it('shows the four highlights and the three "What I bring" cards', () => {
        renderHome()

        const highlights = screen.getByRole('region', { name: 'Highlights' })
        expect(within(highlights).getAllByRole('listitem')).toHaveLength(HIGHLIGHTS.length)
        expect(HIGHLIGHTS).toHaveLength(4)
        for (const capability of WHAT_I_BRING) {
            expect(screen.getByRole('heading', { level: 3, name: capability.title })).toBeInTheDocument()
        }
    })

    it('does not mention freelance work, remote roles or Mumbai (except in the award name)', () => {
        const { container } = renderHome()

        // "Mumbai" is allowed only in the hackathon award's name.
        const text = container.textContent?.replace('Paytm Build for India AI Hackathon - Mumbai 2026', '')
        expect(text).not.toMatch(/freelanc|remote|mumbai/i)
    })

    it('opens the existing chatbot when the chat invitation is clicked', async () => {
        const maximize = vi.fn()
        const user = userEvent.setup()
        renderHome()
        // Stand-in for the ChatbotWidget's own maximize button.
        const fakeChatbotButton = document.createElement('button')
        fakeChatbotButton.setAttribute('aria-label', 'Maximize chat')
        fakeChatbotButton.addEventListener('click', maximize)
        document.body.appendChild(fakeChatbotButton)

        try {
            await user.click(screen.getByRole('button', { name: new RegExp(CHAT_INVITE.slice(0, 30)) }))
            expect(maximize).toHaveBeenCalledTimes(1)
        } finally {
            fakeChatbotButton.remove()
        }
    })

    it('ends with the Pune hiring call to action', () => {
        renderHome()

        expect(screen.getByRole('heading', { level: 2, name: HIRING_CTA.heading })).toBeInTheDocument()
    })
})

describe('HomePage hero buttons', () => {
    it('styles all three hero buttons the same way', () => {
        render(
            <MemoryRouter>
                <HomePage />
            </MemoryRouter>,
        )

        const { buttons } = HERO
        const classes = [buttons.primary.label, buttons.projects.label, buttons.contact.label].map(
            (name) => within(document.querySelector('.home-hero') as HTMLElement).getByRole('link', { name }).className,
        )
        expect(new Set(classes).size).toBe(1)
        expect(classes[0]).toContain('home-button-secondary')
    })
})
