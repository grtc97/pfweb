import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { FEATURED_PROJECTS, HOME_PROJECTS, type FeaturedProject } from '../../content/projects'
import { FeaturedProjects, visibleProjects } from './FeaturedProjects'
import { HiringCta } from './HiringCta'

const FINISHED: FeaturedProject = {
    id: 'finished',
    title: 'Finished Project',
    featured: true,
    outcome: 'Does a real thing.',
    metric: 'TODO: metric',
    tags: ['Python', 'TODO: more tags'],
    codeUrl: 'https://github.com/example/finished',
    liveUrl: 'TODO: live URL',
}

const UNFINISHED: FeaturedProject = {
    id: 'unfinished',
    title: 'Unfinished Project',
    featured: true,
    outcome: 'TODO: description',
    tags: ['TODO: stack'],
}

function renderInRouter(ui: React.ReactElement) {
    return render(<MemoryRouter>{ui}</MemoryRouter>)
}

describe('FeaturedProjects', () => {
    it('features exactly the projects marked featured, and never NyayaGate or WebMCP', () => {
        expect(HOME_PROJECTS.map((project) => project.title)).toEqual(
            FEATURED_PROJECTS.filter((project) => project.featured).map((project) => project.title),
        )
        const allTitles = FEATURED_PROJECTS.map((project) => project.title).join(' ')
        expect(allTitles).not.toMatch(/NyayaGate|WebMCP/i)
    })

    it('in production, hides placeholder fields and projects that are still placeholders', () => {
        const { container } = renderInRouter(
            <FeaturedProjects projects={[FINISHED, UNFINISHED]} showPlaceholders={false} />,
        )

        expect(screen.getByRole('heading', { name: 'Finished Project' })).toBeInTheDocument()
        expect(screen.queryByRole('heading', { name: 'Unfinished Project' })).not.toBeInTheDocument()
        expect(container.textContent).not.toMatch(/TODO/)
        expect(screen.getByText('Python')).toBeInTheDocument()
        expect(screen.queryByRole('link', { name: /Live demo/ })).not.toBeInTheDocument()
    })

    it('in development, shows placeholders highlighted so they are easy to spot', () => {
        const { container } = renderInRouter(<FeaturedProjects projects={[FINISHED, UNFINISHED]} showPlaceholders />)

        expect(screen.getByRole('heading', { name: 'Unfinished Project' })).toBeInTheDocument()
        expect(container.querySelectorAll('.home-todo').length).toBeGreaterThan(0)
    })

    it('links "Read more" to the project\'s own card on the Projects page, and code to GitHub in a new tab', () => {
        renderInRouter(<FeaturedProjects projects={[FINISHED]} showPlaceholders={false} />)

        expect(screen.getByRole('link', { name: 'Read more about Finished Project' })).toHaveAttribute(
            'href',
            '/projects#finished',
        )
        const code = screen.getByRole('link', { name: /Code/ })
        expect(code).toHaveAttribute('href', 'https://github.com/example/finished')
        expect(code).toHaveAttribute('rel', 'noopener noreferrer')
    })

    it('visibleProjects keeps everything when placeholders are shown', () => {
        expect(visibleProjects([FINISHED, UNFINISHED], true)).toHaveLength(2)
        expect(visibleProjects([FINISHED, UNFINISHED], false)).toEqual([FINISHED])
    })
})

describe('HiringCta', () => {
    it('hides the email button in production while the email is still a placeholder', () => {
        renderInRouter(<HiringCta email="TODO_EMAIL" showPlaceholders={false} />)

        expect(screen.queryByText(/TODO/)).not.toBeInTheDocument()
        expect(screen.queryByRole('link', { name: 'Email' })).not.toBeInTheDocument()
        expect(screen.getByRole('link', { name: /LinkedIn/ })).toBeInTheDocument()
        expect(screen.getByRole('link', { name: 'View Experience' })).toHaveAttribute('href', '/experience')
    })

    it('shows a mailto link once a real email is set', () => {
        renderInRouter(<HiringCta email="someone@example.com" showPlaceholders={false} />)

        expect(screen.getByRole('link', { name: 'Email' })).toHaveAttribute('href', 'mailto:someone@example.com')
    })
})
