/**
 * Projects, in display order. Used by the Home page (projects marked
 * `featured`, as compact cards) and the Projects page (all projects, with
 * details). Values starting with "TODO" are placeholders (see placeholders.ts):
 * fill them in, never invent metrics. No years are shown, by choice.
 */

import { PROJECTS_LINK } from './home'

export type FeaturedProject = {
    /** Also the card's anchor on the Projects page: /projects#<id>. */
    id: string
    title: string
    /** Shown on the Home page when true. */
    featured: boolean
    /** Where it was built, e.g. "Personal project" or a company name. */
    context?: string
    /** One-line outcome shown on both pages. */
    outcome: string
    /** Optional measured result, e.g. "Cut LLM cost by X% in testing". */
    metric?: string
    /** How it works, shown on the Projects page only. */
    details?: string[]
    tags: string[]
    /** Source code link, if public. */
    codeUrl?: string
    /** Live demo link, if there is one. */
    liveUrl?: string
    /** Adds a "Try the assistant" button that opens this site's chatbot. */
    opensChatbot?: boolean
}

/** Link to one project's card on the Projects page. */
export function projectAnchorLink(project: FeaturedProject): string {
    return `${PROJECTS_LINK}#${project.id}`
}

export const FEATURED_PROJECTS: FeaturedProject[] = [
    {
        id: 'briefdesk',
        title: 'BriefDesk: Multi-Agent Legal RAG System',
        featured: true,
        context: 'Freelance client project',
        outcome: 'Multi-agent RAG system that turns case papers into a cited hearing pack for lawyers.',
        metric: 'Its verifier reached 99% accuracy on 4000+ quote checks.',
        details: [
            'Custom agent harness on LangChain with tool limits, context budgets and restart recovery.',
            'RAG pipeline with hybrid search and reranking in Qdrant for 2000+ judgments.',
            'MCP server that gives agents search and verification tools.',
            'Langfuse tracing, and deployment on GCP Cloud Run.',
        ],
        tags: ['Multi-agent', 'RAG', 'MCP', 'LangChain', 'Qdrant', 'Langfuse', 'Python', 'GCP'],
        liveUrl: 'https://briefdesk-demo-5tgffopoiq-el.a.run.app',
    },
    {
        id: 'zero-token-architecture-finance-chatbot',
        title: 'Zero Token Architecture Finance Chatbot',
        featured: true,
        context: 'Freelance project for a small finance company in Pune',
        outcome:
            'Corporate-finance assistant that routes routine questions to deterministic "artifacts" answered with zero LLM tokens, and escalates to a paid LLM only when needed, with per-reply cost tracking.',
        metric: 'Reduced LLM token cost by 70%.',
        details: [
            'A low-cost router model picks who answers each message, and asks for missing inputs instead of guessing.',
            'Code artifacts (regression, classification and clustering on uploaded CSVs; loan amortisation and WACC calculators) and template artifacts managed in an admin area with drafts, publishing and version history.',
            'Per-reply cost tracking against an "LLM answers everything" baseline, plus a dashboard of tokens, spend, savings and escalation rate.',
        ],
        tags: ['Zero Token Architecture', 'LLM', 'Python', 'LLM cost optimization', 'LLM router', 'chatbot', 'finance'],
        codeUrl: 'https://github.com/grtc97/zero-token-architecture-finance-chatbot',
    },
    {
        id: 'wakau-recommendation-system',
        title: 'Wakau Recommendation System',
        featured: true,
        context: 'JetSynthesys',
        outcome:
            'Multimodal content recommendations for a short-video app. Part of the Amazon AI Awards 2021 win (Best B2C Innovation, Wakau team).',
        metric: 'Raised overall user engagement by 74%.',
        details: [
            'Recommendation engine using clustering, nearest neighbors, SVD-based collaborative filtering and cold-start indices.',
            'Built and deployed data science models to analyze video, image, audio, text and interaction data.',
            'Developed prototypes using AWS services and optimized their cost.',
        ],
        tags: ['Python', 'Deep Learning', 'Machine Learning', 'Recommendation Systems', 'Predictive Modeling', 'AWS'],
        liveUrl: 'https://play.google.com/store/apps/details?id=com.jet.wakau&hl=en_IN',
    },
    {
        id: 'ai-audio-crbt',
        title: 'AI-based Audio CRBT System for Airtel-Wynk',
        featured: false,
        context: 'JetSynthesys',
        outcome:
            'AI system that generates caller tunes (CRBT) from Airtel-Wynk songs. Proposed the project and won the work order.',
        details: [
            'U-Net CNN that separates vocals and music.',
            'Audio analysis that identifies the most representative part of each song.',
            'Creates CRBTs with the required length and special effects.',
        ],
        tags: ['Python', 'Deep Learning', 'Machine Learning'],
    },
    {
        id: 'portfolio-ai-assistant',
        title: 'This portfolio and its AI assistant',
        featured: false,
        context: 'Personal project',
        outcome:
            "The site you're on: a React front end with a RAG chatbot, backed by a FastAPI service, that answers from my portfolio content and cites its sources.",
        details: [
            'Hybrid retrieval in Qdrant that combines embeddings with keyword search.',
            'Daily token budget and rate limits kept in Redis, with requests traced in Langfuse.',
        ],
        tags: [
            'React',
            'TypeScript',
            'FastAPI',
            'OpenAI API',
            'RAG',
            'Qdrant',
            'Redis',
            'Langfuse',
            'Vercel',
            'Render',
        ],
        codeUrl: 'https://github.com/grtc97/pfweb',
        opensChatbot: true,
    },
]

/** Projects shown on the Home page. */
export const HOME_PROJECTS = FEATURED_PROJECTS.filter((project) => project.featured)
