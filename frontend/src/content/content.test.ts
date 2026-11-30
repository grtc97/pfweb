/**
 * Guards for hand-edited content (profile.ts, experience.ts, projects.ts):
 * catches empty fields, inconsistent year formats, duplicate ids, broken
 * links and wording that no longer fits the positioning.
 */

import { describe, expect, it } from 'vitest'

import { EARLIER_EXPERIENCE, EDUCATION, EXPERIENCE, HONORS, SKILL_GROUPS } from './experience'
import { HERO } from './home'
import { isPlaceholder } from './placeholders'
import { CONTACT_LINKS, PROFILE, SOCIAL_LINKS } from './profile'
import { FEATURED_PROJECTS } from './projects'

/** "2021 – 2022": four digits, space, en dash, space, four digits. */
const YEARS = /^\d{4} – \d{4}$/
const ALL_ROLES = [...EXPERIENCE, ...EARLIER_EXPERIENCE]
const nonEmpty = (value: string) => value.trim().length > 0

describe('profile.ts', () => {
    it('has a name, title and location, used by the Home hero too', () => {
        expect(nonEmpty(PROFILE.name) && nonEmpty(PROFILE.title) && nonEmpty(PROFILE.location)).toBe(true)
        expect(HERO.name).toBe(PROFILE.name)
        expect(HERO.title).toBe(PROFILE.title)
        expect(HERO.location).toBe(PROFILE.location)
    })

    it('has valid https profile links', () => {
        for (const url of [...Object.values(SOCIAL_LINKS), ...CONTACT_LINKS.map((link) => link.url)]) {
            expect(new URL(url).protocol).toBe('https:')
        }
        expect(CONTACT_LINKS.map((link) => link.label)).toEqual(['LinkedIn', 'GitHub', 'GitHub (old)'])
    })
})

describe('experience.ts', () => {
    it('every role has a company, title, location, "YYYY – YYYY" years and at least one bullet', () => {
        expect(EXPERIENCE.length).toBeGreaterThan(0)
        for (const role of ALL_ROLES) {
            expect(nonEmpty(role.company) && nonEmpty(role.role) && nonEmpty(role.location)).toBe(true)
            expect(role.duration).toMatch(YEARS)
            expect(role.highlights.length).toBeGreaterThan(0)
            role.highlights.forEach((bullet) => expect(nonEmpty(bullet)).toBe(true))
        }
    })

    it('lists main roles and earlier roles newest first', () => {
        for (const list of [EXPERIENCE, EARLIER_EXPERIENCE]) {
            const starts = list.map((role) => Number(role.duration.slice(0, 4)))
            expect(starts).toEqual([...starts].sort((a, b) => b - a))
        }
    })

    it('every skill group has a name and at least one skill, with no duplicates', () => {
        const all = SKILL_GROUPS.flatMap((group) => {
            expect(nonEmpty(group.name)).toBe(true)
            expect(group.skills.length).toBeGreaterThan(0)
            return group.skills
        })
        expect(new Set(all).size).toBe(all.length)
    })

    it('education uses "YYYY – YYYY" years, and honors are not empty', () => {
        for (const item of EDUCATION) {
            expect(nonEmpty(item.institution) && nonEmpty(item.degree)).toBe(true)
            expect(item.years).toMatch(YEARS)
        }
        HONORS.forEach((honor) => expect(nonEmpty(honor)).toBe(true))
    })
})

describe('projects.ts', () => {
    it('has unique, URL-safe ids and a title for every project', () => {
        const ids = FEATURED_PROJECTS.map((project) => project.id)
        expect(new Set(ids).size).toBe(ids.length)
        ids.forEach((id) => expect(id).toMatch(/^[a-z0-9]+(-[a-z0-9]+)*$/))
        FEATURED_PROJECTS.forEach((project) => expect(nonEmpty(project.title)).toBe(true))
    })

    it('uses valid https links (or TODO placeholders)', () => {
        for (const project of FEATURED_PROJECTS) {
            for (const url of [project.codeUrl, project.liveUrl]) {
                if (url && !isPlaceholder(url)) {
                    expect(new URL(url).protocol).toBe('https:')
                }
            }
        }
    })
})
