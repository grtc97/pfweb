import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { SiteLink } from './SiteLink'

describe('SiteLink', () => {
    it('navigates with the router (no page reload) inside the app', async () => {
        const onClick = vi.fn()
        render(
            <MemoryRouter initialEntries={['/']}>
                <SiteLink to="/projects#wakau" onClick={onClick}>
                    Wakau
                </SiteLink>
                <Routes>
                    <Route path="/" element={<p>Home page</p>} />
                    <Route path="/projects" element={<p>Projects page</p>} />
                </Routes>
            </MemoryRouter>,
        )

        await userEvent.setup().click(screen.getByRole('link', { name: 'Wakau' }))

        expect(screen.getByText('Projects page')).toBeInTheDocument()
        expect(onClick).toHaveBeenCalledOnce()
    })

    it('is a plain link outside a router', () => {
        render(<SiteLink to="/contact">Contact</SiteLink>)

        expect(screen.getByRole('link', { name: 'Contact' })).toHaveAttribute('href', '/contact')
    })
})
