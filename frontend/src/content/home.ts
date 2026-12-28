/**
 * All Home page text and links, kept separate from layout so they can be
 * edited without touching components. Values starting with "TODO" are
 * placeholders (see placeholders.ts). Name, title, location and profile
 * links come from profile.ts, the single source used across the site.
 */

import { PROFILE } from './profile'

export { SOCIAL_LINKS } from './profile'

/** The Projects page. "Explore Projects" links here; each project's "Read
 *  more" links to its own card on it (see projectAnchorLink in projects.ts). */
export const PROJECTS_LINK = '/projects'

export const EXPERIENCE_LINK = '/experience'
export const CONTACT_LINK = '/contact'

/** Public contact email for the hiring call to action; empty hides the Email button. */
export const CONTACT_EMAIL = ''

export const PAGE_TITLE = 'Ganesh R | Senior AI Engineer & Data Scientist'

export const HERO = {
    name: PROFILE.name,
    title: PROFILE.title,
    valueStatement:
        'I build and deploy production AI & Data Science systems (RAG chatbots, agentic automation workflows and ML models) that solve real business problems.',
    location: PROFILE.location,
    positioning: 'Exploring full-time roles in Generative AI and Data Science.',
    buttons: {
        primary: { label: 'View Experience', href: EXPERIENCE_LINK },
        projects: { label: 'Explore Projects', href: PROJECTS_LINK },
        contact: { label: "Let's Connect", href: CONTACT_LINK },
    },
} as const

export const CHAT_INVITE =
    "Ask my AI assistant about my experience. It's a RAG chatbot I built that answers from my portfolio, running live on this site."

export type Highlight = { icon?: string; value: string; label?: string }

export const HIGHLIGHTS: Highlight[] = [
    { value: '5+ Years in AI & Data Science' },
    { icon: '🏆', value: 'Winner: Paytm Build for India AI Hackathon - Mumbai 2026' },
    { icon: '🏆', value: 'Amazon AI Awards 2021', label: 'Best B2C Innovation (Wakau team, JetSynthesys)' },
    { value: 'M.S. Computer Science', label: 'University of Minnesota, Twin Cities' },
]

export type Capability = { title: string; description: string }

export const WHAT_I_BRING: Capability[] = [
    {
        title: 'GenAI & RAG Systems',
        description:
            'RAG chatbots, LLM cost optimization with zero token architecture, LLM fine-tuning, quantization and evaluation.',
    },
    {
        title: 'AI Agents & Automation',
        description: 'Multi-agent systems, MCP servers and tool-using agentic workflows for business automation.',
    },
    {
        title: 'ML & DL',
        description:
            'Experience working with multimodal data (video, image, audio, text, interactions), building predictive models, feature engineering.',
    },
]

export const HIRING_CTA = {
    heading: "Hiring for a Senior AI / Data Science role in Pune? Let's connect.",
    emailLabel: 'Email',
    linkedinLabel: 'LinkedIn',
    experienceLabel: 'View Experience',
} as const
