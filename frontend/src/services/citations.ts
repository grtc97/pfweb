/**
 * Citations in RAG answers. The backend sends the numbered sources it gave
 * the model (a "sources" stream event); the model writes [1], [2] ... in its
 * answer. These helpers find which numbers the answer actually cites and keep
 * only safe on-site links.
 */

import type { ChatSourceRef } from '../types/portfolio'

// [n] not followed by "(" (that would be a Markdown link label like [1](https://…)).
const CITATION = /\[(\d{1,2})\](?!\()/g

/** True for same-site paths such as "/projects#wakau" (no scheme, no "//host"). */
export function isSitePath(url: string): boolean {
    return /^\/(?!\/)[A-Za-z0-9\-._~/#?=&%]*$/.test(url)
}

/** Keep only well-formed sources with a safe on-site link, one per number. */
export function sanitizeSources(raw: unknown): ChatSourceRef[] {
    if (!Array.isArray(raw)) {
        return []
    }
    const seen = new Set<number>()
    const sources: ChatSourceRef[] = []
    for (const item of raw) {
        if (typeof item !== 'object' || item === null) {
            continue
        }
        const { number, title, section, url } = item as Record<string, unknown>
        if (
            typeof number !== 'number' ||
            !Number.isInteger(number) ||
            seen.has(number) ||
            typeof title !== 'string' ||
            typeof url !== 'string' ||
            !isSitePath(url)
        ) {
            continue
        }
        seen.add(number)
        sources.push({ number, title, section: typeof section === 'string' ? section : '', url })
    }
    return sources
}

/** The source numbers an answer cites, in order of first appearance. */
export function citedNumbers(text: string): number[] {
    const numbers: number[] = []
    for (const match of text.matchAll(CITATION)) {
        const value = Number(match[1])
        if (!numbers.includes(value)) {
            numbers.push(value)
        }
    }
    return numbers
}

/** The sources an answer actually cites (uncited retrieval results are left out), by number. */
export function citedSources(text: string, sources: ChatSourceRef[] | undefined): ChatSourceRef[] {
    if (!sources?.length) {
        return []
    }
    const cited = new Set(citedNumbers(text))
    return sources.filter((source) => cited.has(source.number)).sort((a, b) => a.number - b.number)
}
