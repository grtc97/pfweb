/**
 * Who you are: name, title, location and profile links. This is the single
 * source for the shared page header, the Home hero, the footer and the
 * Contact page links. Change a value here and every page updates.
 */

import type { ContactLink } from '../types/portfolio'

export const PROFILE = {
    name: 'Ganesh R',
    title: 'Senior AI Engineer / Data Scientist · Generative AI, RAG & AI Agents',
    location: 'Pune, India',
} as const

export const SOCIAL_LINKS = {
    linkedin: 'https://www.linkedin.com/in/ganeshr5',
    github: 'https://github.com/grtc97',
    githubOld: 'https://github.com/ganeshr5',
} as const

/** Profile links shown as buttons on the Contact page, in this order. */
export const CONTACT_LINKS: ContactLink[] = [
    { label: 'LinkedIn', url: SOCIAL_LINKS.linkedin },
    { label: 'GitHub', url: SOCIAL_LINKS.github },
    { label: 'GitHub (old)', url: SOCIAL_LINKS.githubOld },
]
