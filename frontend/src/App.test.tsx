import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import * as api from './services/api'
import { PROFILE } from './content/profile'

vi.mock('./services/api')

const mockedApi = vi.mocked(api)

function container_hasSharedHeader(): boolean {
    return document.querySelector('.page-header h1') !== null
}

function renderApp(initialPath = '/') {
    return render(
        <MemoryRouter initialEntries={[initialPath]}>
            <App />
        </MemoryRouter>,
    )
}

describe('App', () => {
    beforeEach(() => {
        vi.resetAllMocks()
        mockedApi.pingBackend.mockResolvedValue({
            status: 'ok',
            chat_mode: 'mock',
            chat_content_loaded: true,
            chat_content_file_exists: true,
            openai_configured: true,
        })
    })

    it('renders pages straight away, with no loading or error screen', () => {
        renderApp('/experience')

        // Content is built in, so the page is there on the first render.
        expect(screen.getByRole('heading', { level: 1, name: PROFILE.name })).toBeInTheDocument()
        expect(screen.getByText(PROFILE.title)).toBeInTheDocument()
        expect(screen.queryByText(/loading/i)).not.toBeInTheDocument()
    })

    it('shows the Home hero instead of the shared header on Home, with a single h1', () => {
        const { container } = renderApp('/')

        expect(screen.getByRole('heading', { level: 1, name: PROFILE.name })).toBeInTheDocument()
        expect(container.querySelectorAll('h1')).toHaveLength(1)
        expect(container.querySelector('.page-header')).toBeNull()
    })

    it('keeps the shared header (name, title, location from profile.ts) on the other pages', () => {
        const { container } = renderApp('/contact')

        expect(screen.getByRole('heading', { name: "Let's Connect" })).toBeInTheDocument()
        expect(container.querySelector('.page-header h1')).toHaveTextContent(PROFILE.name)
        expect(container.querySelector('.page-header .headline')).toHaveTextContent(PROFILE.title)
        expect(container.querySelector('.page-header .location')).toHaveTextContent(PROFILE.location)
        expect(container.querySelectorAll('h1')).toHaveLength(1)
    })

    it('shows a copyright notice at the bottom with the current year and name, without "All rights reserved"', () => {
        renderApp()

        const currentYear = new Date().getFullYear().toString()
        expect(screen.getByText(new RegExp(`${currentYear}.*${PROFILE.name}`))).toBeInTheDocument()
        expect(screen.queryByText(/all rights reserved/i)).not.toBeInTheDocument()
    })

    describe('navigation', () => {
        it("shows Home by default, and not the other pages' sections", async () => {
            renderApp('/')

            expect(await screen.findByRole('heading', { name: 'What I bring' })).toBeInTheDocument()
            expect(screen.getByRole('heading', { name: 'Featured projects' })).toBeInTheDocument()
            expect(screen.queryByRole('heading', { name: 'Education' })).not.toBeInTheDocument()
            expect(screen.queryByRole('heading', { name: 'Skills' })).not.toBeInTheDocument()
            expect(screen.queryByRole('heading', { name: "Let's Connect" })).not.toBeInTheDocument()
        })

        it('navigates to Experience (Experience, Skills, Education, Honors & Awards, in that order) via the nav link', async () => {
            const user = userEvent.setup()
            renderApp('/')

            await screen.findByRole('heading', { name: 'What I bring' })
            await user.click(
                within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Experience' }),
            )

            expect(await screen.findByRole('heading', { name: 'Skills' })).toBeInTheDocument()
            expect(screen.getByRole('heading', { name: 'Education' })).toBeInTheDocument()
            expect(screen.getByRole('heading', { name: 'Experience' })).toBeInTheDocument()
            expect(screen.queryByRole('heading', { name: 'Projects' })).not.toBeInTheDocument()
            expect(screen.getByRole('heading', { name: 'Honors & Awards' })).toBeInTheDocument()
            expect(screen.getByRole('heading', { name: 'Earlier roles' })).toBeInTheDocument()
            expect(screen.queryByRole('heading', { name: 'What I bring' })).not.toBeInTheDocument()

            // Experience leads (a senior profile), then Skills, Education and Honors.
            const headingOrder = screen
                .getAllByRole('heading', { level: 2 })
                .map((heading) => heading.textContent)
                .filter((text) => ['Experience', 'Skills', 'Education', 'Honors & Awards'].includes(text ?? ''))
            expect(headingOrder).toEqual(['Experience', 'Skills', 'Education', 'Honors & Awards'])
        })

        it('navigates to the Projects page via the nav link', async () => {
            const user = userEvent.setup()
            renderApp('/')

            await screen.findByRole('heading', { name: 'What I bring' })
            await user.click(
                within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Projects' }),
            )

            expect(await screen.findByRole('heading', { level: 2, name: 'Projects' })).toBeInTheDocument()
            expect(screen.getByRole('heading', { name: 'Zero Token Architecture Finance Chatbot' })).toBeInTheDocument()
            expect(container_hasSharedHeader()).toBe(true)
        })

        it('has no Blog tab, and old /blog links go to Home', async () => {
            renderApp('/blog')

            expect(await screen.findByRole('heading', { name: 'What I bring' })).toBeInTheDocument()
            const nav = screen.getByRole('navigation', { name: 'Main' })
            expect(
                within(nav)
                    .getAllByRole('link')
                    .map((link) => link.textContent),
            ).toEqual(['Home', 'Experience', 'Projects', 'Contact'])
        })

        it.each(['/nosuchpage', '/projects/old-link'])('sends the unknown address %s to Home', async (path) => {
            renderApp(path)

            expect(await screen.findByRole('heading', { name: 'What I bring' })).toBeInTheDocument()
        })

        it('navigates to Contact, showing the contact form and links', async () => {
            const user = userEvent.setup()
            renderApp('/')

            await screen.findByRole('heading', { name: 'What I bring' })
            await user.click(
                within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Contact' }),
            )

            expect(await screen.findByRole('heading', { name: "Let's Connect" })).toBeInTheDocument()
            expect(screen.getByRole('link', { name: /^LinkedIn \(opens/ })).toBeInTheDocument()
            expect(screen.getByRole('button', { name: /send message/i })).toBeInTheDocument()
        })

        it('renders the nav as a full-width bar above the portfolio, not nested inside it', async () => {
            const { container } = renderApp('/')
            await screen.findByRole('heading', { name: 'What I bring' })

            const navBar = container.querySelector('.site-nav-bar')
            const appLayout = container.querySelector('.app-layout')
            const mainContent = container.querySelector('.main-content')

            expect(navBar).not.toBeNull()
            // A direct child of .app-layout (sibling of .main-content/.sidebar),
            // not nested inside the portfolio column, so it can span the full
            // width of the site rather than just the portfolio's 65% column.
            expect(navBar!.parentElement).toBe(appLayout)
            expect(mainContent!.contains(navBar)).toBe(false)
        })

        it('marks the active nav link for the current page', async () => {
            renderApp('/experience')

            const experienceLink = await screen.findByRole('link', { name: 'Experience' })
            const homeLink = screen.getByRole('link', { name: 'Home' })

            expect(experienceLink).toHaveClass('site-nav-link-active')
            expect(homeLink).not.toHaveClass('site-nav-link-active')
        })
    })
})
