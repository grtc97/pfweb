import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { BUTTON_CLASS } from '../components/common/buttonStyles'
import { SOCIAL_LINKS } from '../content/home'
import { EARLIER_EXPERIENCE, EXPERIENCE, SKILL_GROUPS } from '../content/experience'
import { EXPERIENCE_PAGE } from '../content/pages'
import { ExperiencePage } from './ExperiencePage'

function renderExperience() {
    return render(
        <MemoryRouter>
            <ExperiencePage />
        </MemoryRouter>,
    )
}

describe('ExperiencePage (real content)', () => {
    it('orders sections Experience, Skills, Education, Honors & Awards', () => {
        renderExperience()

        const sections = screen
            .getAllByRole('heading', { level: 2 })
            .map((heading) => heading.textContent)
            .slice(0, 4)
        expect(sections).toEqual(['Experience', 'Skills', 'Education', 'Honors & Awards'])
    })

    it('shows each role as its title, then company · location and years', () => {
        renderExperience()

        const [first] = EXPERIENCE
        const card = screen.getByRole('heading', { level: 3, name: first.role }).closest('article')!
        expect(within(card).getByText(`${first.company} · ${first.location}`)).toBeInTheDocument()
        expect(within(card).getByText(first.duration)).toBeInTheDocument()
        // Earlier roles are compact (h4), never full role cards (h3).
        for (const earlier of EARLIER_EXPERIENCE) {
            expect(screen.queryByRole('heading', { level: 3, name: earlier.role })).not.toBeInTheDocument()
        }
    })

    it('puts the Amazon AI Awards bullet under JetSynthesys and keeps the Honors section', () => {
        renderExperience()

        const jetSynthesys = screen.getByText('JetSynthesys · Pune, India').closest('article')!
        expect(within(jetSynthesys).getByText(/Amazon AI Awards 2021/)).toBeInTheDocument()
        expect(screen.getByRole('heading', { level: 2, name: 'Honors & Awards' })).toBeInTheDocument()
    })

    it('lists older roles compactly under "Earlier roles"', () => {
        renderExperience()

        expect(screen.getByRole('heading', { level: 3, name: 'Earlier roles' })).toBeInTheDocument()
        expect(
            screen.getByRole('heading', {
                level: 4,
                name: /Software Development Research Assistant · Indian Institute of Technology Bombay/,
            }),
        ).toBeInTheDocument()
        const earlier = screen.getAllByRole('heading', { level: 4 }).map((heading) => heading.textContent)
        expect(earlier).toEqual(EARLIER_EXPERIENCE.map((item) => `${item.role} · ${item.company}`))
    })

    it('shows every skill group as a labelled list with its skills', () => {
        renderExperience()

        for (const group of SKILL_GROUPS) {
            const list = screen.getByRole('list', { name: group.name })
            expect(
                within(list)
                    .getAllByRole('listitem')
                    .map((item) => item.textContent),
            ).toEqual(group.skills)
        }
    })

    it('shows education with the degree first and years without brackets', () => {
        renderExperience()

        expect(screen.getByRole('heading', { level: 3, name: 'M.S., Computer Science' })).toBeInTheDocument()
        expect(screen.getByText('University of Minnesota, Twin Cities')).toBeInTheDocument()
        expect(screen.getByText('2013 – 2015')).toBeInTheDocument()
    })

    it('has no Projects section (projects live on their own page)', () => {
        renderExperience()

        expect(screen.queryByRole('heading', { name: 'Projects' })).not.toBeInTheDocument()
    })

    it('never skips a heading level (h2 → h3 → h4)', () => {
        const { container } = renderExperience()

        const levels = [...container.querySelectorAll('h2, h3, h4')].map((heading) => Number(heading.tagName[1]))
        levels.forEach((level, index) => {
            if (index > 0) {
                expect(level - levels[index - 1]).toBeLessThanOrEqual(1)
            }
        })
    })

    it('sets the tab title and ends with LinkedIn, contact and projects links', () => {
        renderExperience()

        expect(document.title).toBe(EXPERIENCE_PAGE.title)
        expect(screen.getByRole('link', { name: /LinkedIn/ })).toHaveAttribute('href', SOCIAL_LINKS.linkedin)
        expect(screen.getByRole('link', { name: EXPERIENCE_PAGE.cta.contact.label })).toHaveAttribute(
            'href',
            '/contact',
        )
        expect(screen.getByRole('link', { name: 'Explore Projects' })).toHaveAttribute('href', '/projects')
    })

    it('uses the same outline button style for every call-to-action button', () => {
        renderExperience()

        const cta = screen.getByRole('heading', { name: EXPERIENCE_PAGE.cta.heading }).closest('section')!
        const classes = within(cta)
            .getAllByRole('link')
            .map((link) => link.className)
        expect(new Set(classes)).toEqual(new Set([BUTTON_CLASS]))
    })
})
