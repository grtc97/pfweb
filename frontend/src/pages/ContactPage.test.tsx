import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { BUTTON_CLASS } from '../components/common/buttonStyles'
import { CONTACT_PAGE } from '../content/pages'
import * as api from '../services/api'
import { ContactPage } from './ContactPage'

vi.mock('../services/api')
void api

function renderContact() {
    return render(<ContactPage />)
}

describe('ContactPage (real content)', () => {
    it('is headed "Let\'s Connect" and sets the tab title', () => {
        renderContact()

        expect(screen.getByRole('heading', { level: 2, name: "Let's Connect" })).toBeInTheDocument()
        expect(document.title).toBe(CONTACT_PAGE.title)
    })

    it('shows the job-search and networking text, with no freelance wording', () => {
        const { container } = renderContact()

        expect(
            screen.getByText(/exploring full-time roles in Generative AI and Data Science in Pune/),
        ).toBeInTheDocument()
        expect(screen.getByText(/builders, entrepreneurs/)).toBeInTheDocument()
        expect(screen.getByText(/intersection of law and technology/)).toBeInTheDocument()
        expect(container.textContent).not.toMatch(/freelanc/i)
    })

    it('keeps all three profile links, opening safely in a new tab', () => {
        renderContact()

        const labels = ['LinkedIn', 'GitHub', 'GitHub (old)']
        for (const label of labels) {
            const link = screen.getByRole('link', { name: new RegExp(`^${label.replace(/[()]/g, '\\$&')} \\(opens`) })
            expect(link).toHaveAttribute('target', '_blank')
            expect(link).toHaveAttribute('rel', 'noopener noreferrer')
            expect(link.className).toBe(BUTTON_CLASS)
        }
    })

    it('shows the contact form with all four labelled fields', () => {
        renderContact()

        for (const field of ['Name', 'Email', 'Subject', 'Message']) {
            expect(screen.getByLabelText(field)).toBeInTheDocument()
        }
        const send = screen.getByRole('button', { name: /send message/i })
        expect(send.className).toContain(BUTTON_CLASS)
    })
})
