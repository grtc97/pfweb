/**
 * Text for the Experience and Projects pages (headings, intro, closing calls
 * to action), kept out of the layout components. The career facts themselves
 * live in src/content/experience.ts (Experience) and
 * src/content/projects.ts (Projects).
 */

import { CONTACT_LINK, EXPERIENCE_LINK, PAGE_TITLE, PROJECTS_LINK, SOCIAL_LINKS } from './home'

export const EXPERIENCE_PAGE = {
    title: PAGE_TITLE,
    headings: {
        experience: 'Experience',
        earlierRoles: 'Earlier roles',
        skills: 'Skills',
        education: 'Education',
        honors: 'Honors & Awards',
    },
    cta: {
        heading: "Want the full picture? Let's talk.",
        linkedin: { label: 'LinkedIn', href: SOCIAL_LINKS.linkedin },
        contact: { label: "Let's Connect", href: CONTACT_LINK },
        projects: { label: 'Explore Projects', href: PROJECTS_LINK },
    },
} as const

export const CONTACT_PAGE = {
    title: PAGE_TITLE,
    heading: "Let's Connect",
    intro: [
        "I'm exploring full-time roles in Generative AI and Data Science in Pune. If you're building a team in this space, I'd be glad to talk.",
        "I also enjoy meeting builders, entrepreneurs and anyone working at the frontier of technology, AI and data science. I'm especially interested in collaborating with people working at the intersection of law and technology.",
    ],
} as const

export const PROJECTS_PAGE = {
    title: PAGE_TITLE,
    heading: 'Projects',
    intro: "Selected work in generative AI, agents and machine learning, with code where it's public.",
    cta: {
        heading: "Want to know how any of these were built? Ask my AI assistant, or let's talk.",
        assistantLabel: 'Ask the assistant',
        contact: { label: "Let's Connect", href: CONTACT_LINK },
        experience: { label: 'View Experience', href: EXPERIENCE_LINK },
    },
} as const
