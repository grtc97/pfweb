import { describe, expect, it } from 'vitest'

import { isPlaceholder, shouldShowPlaceholders } from './placeholders'

describe('placeholders', () => {
    it('treats TODO values and empty values as placeholders', () => {
        expect(isPlaceholder('TODO_EMAIL')).toBe(true)
        expect(isPlaceholder('TODO: live URL')).toBe(true)
        expect(isPlaceholder('  todo later')).toBe(true)
        expect(isPlaceholder('')).toBe(true)
        expect(isPlaceholder(undefined)).toBe(true)
    })

    it('treats real values as filled in', () => {
        expect(isPlaceholder('someone@example.com')).toBe(false)
        expect(isPlaceholder('https://github.com/grtc97')).toBe(false)
    })

    it('shows placeholders only in development', () => {
        expect(shouldShowPlaceholders(true)).toBe(true)
        expect(shouldShowPlaceholders(false)).toBe(false)
    })
})
