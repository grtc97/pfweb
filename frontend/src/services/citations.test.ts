import { describe, expect, it } from 'vitest'

import { citedNumbers, citedSources, isSitePath, sanitizeSources } from './citations'

const SOURCES = [
    { number: 2, title: 'Wakau', section: 'Projects', url: '/projects#wakau' },
    { number: 1, title: 'JetSynthesys', section: 'Experience', url: '/experience#experience' },
    { number: 3, title: 'Skills', section: 'Technical Skills', url: '/experience#skills' },
]

describe('isSitePath', () => {
    it('accepts on-site paths only', () => {
        expect(isSitePath('/projects#wakau-recommendation-system')).toBe(true)
        expect(isSitePath('/')).toBe(true)
        expect(isSitePath('//evil.example.com')).toBe(false)
        expect(isSitePath('https://example.com')).toBe(false)
        expect(isSitePath('javascript:alert(1)')).toBe(false)
        expect(isSitePath('/a b')).toBe(false)
    })
})

describe('sanitizeSources', () => {
    it('keeps well-formed sources and drops bad, unsafe or repeated ones', () => {
        const raw = [
            SOURCES[1],
            { number: 1, title: 'Duplicate', section: '', url: '/' },
            { number: 4, title: 'Unsafe', section: '', url: 'https://example.com' },
            { number: '5', title: 'Bad number', section: '', url: '/' },
            { number: 6, title: 'No section', url: '/contact' },
            null,
            'text',
        ]

        expect(sanitizeSources(raw)).toEqual([
            SOURCES[1],
            { number: 6, title: 'No section', section: '', url: '/contact' },
        ])
    })

    it('returns an empty list for anything that is not a list', () => {
        expect(sanitizeSources(undefined)).toEqual([])
        expect(sanitizeSources({ number: 1 })).toEqual([])
    })
})

describe('citedNumbers', () => {
    it('finds [n] markers in order, once each, ignoring Markdown link labels', () => {
        expect(citedNumbers('A [2]. B [1][2]. See [3](https://x.y).')).toEqual([2, 1])
        expect(citedNumbers('No citations here.')).toEqual([])
    })
})

describe('citedSources', () => {
    it('returns only the cited sources, sorted by number', () => {
        expect(citedSources('Wakau [2] at JetSynthesys [1].', SOURCES).map((source) => source.number)).toEqual([1, 2])
    })

    it('returns nothing without sources or citations', () => {
        expect(citedSources('Text [1].', undefined)).toEqual([])
        expect(citedSources('No markers.', SOURCES)).toEqual([])
    })
})
