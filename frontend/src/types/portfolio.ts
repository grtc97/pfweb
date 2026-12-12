/**
 * Shared types: website content (content/profile.ts, content/experience.ts)
 * and the backend API (chat, contact, health).
 */

export type ContactLink = {
    label: string
    url: string
}

export type ExperienceItem = {
    company: string
    role: string
    duration: string
    location: string
    highlights: string[]
}

/** A named group of skills, e.g. "Generative AI & LLMs". */
export type SkillGroup = {
    name: string
    skills: string[]
}

export type EducationItem = {
    institution: string
    degree: string
    years: string
}

export type ChatMessage = {
    role: 'user' | 'assistant'
    content: string
}

/** Where an answer came from: the model, a fixed answer, the salary guard,
 *  the "can't answer right now" fallback, mock mode, a "not in the portfolio"
 *  reply (RAG found nothing relevant) or a fixed small-talk reply. */
export type ChatSource = 'llm' | 'suggested' | 'guard' | 'fallback' | 'mock' | 'abstain' | 'small_talk'

/** A retrieved source the answer may cite as [number] (RAG answers only). */
export type ChatSourceRef = {
    number: number
    title: string
    section: string
    /** On-site path, e.g. "/projects#wakau-recommendation-system". */
    url: string
}

/** The result of a streamed answer, once the stream has finished. */
export type ChatStreamResult = {
    answer: string
    source?: ChatSource
    /** Sources sent before the answer (RAG mode); empty otherwise. */
    sources?: ChatSourceRef[]
    /** The answer's X-Request-ID, used to link a rating to the backend logs. */
    requestId?: string
}

export type FeedbackRating = 'up' | 'down'

export type FeedbackPayload = {
    request_id: string
    rating: FeedbackRating
    source?: ChatSource
    question: string
    answer: string
}

export type ContactMessage = {
    name: string
    email: string
    subject: string
    message: string
}

export type ContactResponse = {
    message: string
    /** False when the backend is in mock mode and no email was actually sent. */
    delivered?: boolean
}

export type HealthResponse = {
    status: string
    chat_mode: string
    chat_content_loaded: boolean
    chat_content_file_exists: boolean
    openai_configured: boolean
    /** False when the chatbot's kill switch is on or its daily budget is used up. */
    chat_available?: boolean
    contact_mode?: string
    contact_configured?: boolean
}
