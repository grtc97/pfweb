import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { BUTTON_CLASS } from '../components/common/buttonStyles'
import { PROJECTS_PAGE } from '../content/pages'
import { isPlaceholder } from '../content/placeholders'
import { FEATURED_PROJECTS } from '../content/projects'
import { ProjectsPage } from './ProjectsPage'

function renderProjects(showPlaceholders: boolean) {
    return render(
        <MemoryRouter>
            <ProjectsPage showPlaceholders={showPlaceholders} />
        </MemoryRouter>,
    )
}

function addFakeChatbotButton(onClick: () => void) {
    const button = document.createElement('button')
    button.setAttribute('aria-label', 'Maximize chat')
    button.addEventListener('click', onClick)
    document.body.appendChild(button)
    return button
}

describe('ProjectsPage', () => {
    afterEach(() => {
        document.querySelectorAll('button[aria-label="Maximize chat"]').forEach((button) => button.remove())
    })

    it('in production shows the finished projects, without "TODO" or years', () => {
        const { container } = renderProjects(false)

        const titles = screen.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent)
        // Every project whose outcome is filled in, in content order; placeholders are hidden.
        expect(titles).toEqual(
            FEATURED_PROJECTS.filter((project) => !isPlaceholder(project.outcome)).map((project) => project.title),
        )
        expect(container.textContent).not.toMatch(/todo/i)
        // No project years (by choice); "Amazon AI Awards 2021" is an award name, not a year line.
        for (const context of container.querySelectorAll('.pj-context')) {
            expect(context.textContent).not.toMatch(/\b(19|20)\d\d\b/)
        }
        expect(container.textContent).not.toMatch(/WebMCP|NyayaGate|LexDiff/i)
    })

    it('gives every card an id so /projects#<id> lands on it', () => {
        const { container } = renderProjects(true)

        for (const project of FEATURED_PROJECTS) {
            expect(container.querySelector(`article#${project.id}`)).not.toBeNull()
        }
    })

    it('shows details, tech tags and a safe code link for the finance chatbot', () => {
        renderProjects(false)

        const card = screen.getByRole('article', { name: 'Zero Token Architecture Finance Chatbot' })
        expect(within(card).getByText('Freelance project for a small finance company in Pune')).toBeInTheDocument()
        expect(within(card).getAllByRole('listitem').length).toBeGreaterThan(3)
        const code = within(card).getByRole('link', { name: /View code/ })
        expect(code).toHaveAttribute('href', 'https://github.com/grtc97/zero-token-architecture-finance-chatbot')
        expect(code).toHaveAttribute('rel', 'noopener noreferrer')
    })

    it('"Try the assistant" and "Ask the assistant" open the existing chatbot', async () => {
        const onOpen = vi.fn()
        addFakeChatbotButton(onOpen)
        const user = userEvent.setup()
        renderProjects(false)

        await user.click(screen.getByRole('button', { name: 'Try the assistant' }))
        await user.click(screen.getByRole('button', { name: PROJECTS_PAGE.cta.assistantLabel }))

        expect(onOpen).toHaveBeenCalledTimes(2)
    })

    it('sets the tab title and ends with contact and experience links', () => {
        renderProjects(false)

        expect(document.title).toBe(PROJECTS_PAGE.title)
        expect(screen.getByRole('link', { name: PROJECTS_PAGE.cta.contact.label })).toHaveAttribute('href', '/contact')
        expect(screen.getByRole('link', { name: 'View Experience' })).toHaveAttribute('href', '/experience')
    })

    it('uses the same outline button style for every call-to-action button', () => {
        renderProjects(false)

        const cta = screen.getByRole('heading', { name: PROJECTS_PAGE.cta.heading }).closest('section')!
        const classes = [...cta.querySelectorAll('a, button')].map((element) => element.className)
        expect(new Set(classes)).toEqual(new Set([BUTTON_CLASS]))
    })
})
