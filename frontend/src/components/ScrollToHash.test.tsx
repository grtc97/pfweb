import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { openChatbot } from '../services/chatbotControl'
import { ScrollToHash, findHashTarget } from './ScrollToHash'

describe('ScrollToHash', () => {
    afterEach(() => {
        document.body.innerHTML = ''
        vi.useRealTimers()
    })

    it('finds the element for a hash, and null for an empty hash', () => {
        document.body.innerHTML = '<section id="projects"></section>'

        expect(findHashTarget('#projects')?.id).toBe('projects')
        expect(findHashTarget('')).toBeNull()
        expect(findHashTarget('#missing')).toBeNull()
    })

    it('scrolls to the target once it appears (e.g. after content loads)', () => {
        vi.useFakeTimers()
        const scrollSpy = vi.fn()

        render(
            <MemoryRouter initialEntries={['/experience#projects']}>
                <ScrollToHash />
            </MemoryRouter>,
        )

        // The section appears a little later, like the Experience page after loading.
        const section = document.createElement('section')
        section.id = 'projects'
        section.scrollIntoView = scrollSpy
        document.body.appendChild(section)

        vi.advanceTimersByTime(100)
        expect(scrollSpy).toHaveBeenCalledTimes(1)
    })
})

describe('openChatbot', () => {
    afterEach(() => {
        document.body.innerHTML = ''
    })

    it('presses the chatbot maximize button', () => {
        const button = document.createElement('button')
        button.setAttribute('aria-label', 'Maximize chat')
        const onClick = vi.fn()
        button.addEventListener('click', onClick)
        document.body.appendChild(button)

        expect(openChatbot()).toBe(true)
        expect(onClick).toHaveBeenCalledTimes(1)
    })

    it('returns false when the chatbot is not on the page', () => {
        vi.spyOn(console, 'warn').mockImplementation(() => {})

        expect(openChatbot()).toBe(false)
    })
})
