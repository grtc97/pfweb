import { afterEach, describe, expect, it, vi } from 'vitest'

import {
    ApiError,
    ChatStreamError,
    RATE_LIMIT_MESSAGE,
    STREAM_INTERRUPTED_MESSAGE,
    parseSseBuffer,
    pingBackend,
    sendContactMessage,
    sendFeedback,
    streamChatMessage,
} from './api'

const ignoreText = () => undefined

/** Ask the chatbot (streaming) and ignore the pieces: for error-path tests. */
function sendChatMessage(message: string, history: []) {
    return streamChatMessage(message, history, ignoreText)
}

/** A fake fetch Response whose body yields the given text chunks. */
function streamingResponse(chunks: string[], options: { failAfter?: number; requestIdHeader?: string } = {}) {
    const encoder = new TextEncoder()
    let index = 0
    return {
        ok: true,
        status: 200,
        headers: { get: (name: string) => (name === 'X-Request-ID' ? (options.requestIdHeader ?? null) : null) },
        body: {
            getReader: () => ({
                read: async () => {
                    if (options.failAfter !== undefined && index === options.failAfter) {
                        throw new TypeError('network error')
                    }
                    if (index < chunks.length) {
                        return { value: encoder.encode(chunks[index++]), done: false }
                    }
                    return { value: undefined, done: true }
                },
            }),
        },
    } as unknown as Response
}

const sse = (payload: object) => `data: ${JSON.stringify(payload)}\n\n`

function mockFetchOnce(response: { ok: boolean; status?: number; json: () => Promise<unknown> }) {
    globalThis.fetch = vi.fn().mockResolvedValue(response as Response)
}

describe('api service', () => {
    afterEach(() => {
        vi.restoreAllMocks()
    })

    it('throws the backend detail message on a JSON error response', async () => {
        mockFetchOnce({ ok: false, json: async () => ({ detail: 'Chatbot request failed' }) })

        await expect(sendChatMessage('hi', [])).rejects.toThrow('Chatbot request failed')
    })

    it('turns a 429 rate-limit response into a friendly "wait a minute" message', async () => {
        mockFetchOnce({ ok: false, status: 429, json: async () => ({ error: 'Rate limit exceeded: 10 per 1 minute' }) })

        const error = await sendChatMessage('hi', []).catch((caught: unknown) => caught)

        expect(error).toBeInstanceOf(ApiError)
        expect((error as ApiError).status).toBe(429)
        expect((error as ApiError).message).toBe(RATE_LIMIT_MESSAGE)
    })

    it('joins pydantic validation-error arrays into a readable message', async () => {
        mockFetchOnce({
            ok: false,
            json: async () => ({ detail: [{ msg: 'field required' }, { msg: 'too long' }] }),
        })

        await expect(sendChatMessage('hi', [])).rejects.toThrow('field required, too long')
    })

    it('falls back to a generic message when the error body has no detail', async () => {
        mockFetchOnce({ ok: false, json: async () => ({}) })

        await expect(pingBackend()).rejects.toThrow('Backend health check failed')
    })

    it('translates a network failure into a friendly message', async () => {
        globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'))

        await expect(pingBackend()).rejects.toThrow('Unable to reach the server')
    })

    it('translates an aborted request into a timeout message', async () => {
        globalThis.fetch = vi.fn().mockRejectedValue(new DOMException('The operation was aborted', 'AbortError'))

        await expect(pingBackend()).rejects.toThrow('timed out')
    })

    it('falls back to the provided message when a non-ok response is not valid JSON', async () => {
        mockFetchOnce({
            ok: false,
            json: async () => {
                throw new SyntaxError('Unexpected token <')
            },
        })

        await expect(pingBackend()).rejects.toThrow('Backend health check failed')
    })

    it('reports an unexpected-response error when an ok response is not valid JSON', async () => {
        mockFetchOnce({
            ok: true,
            json: async () => {
                throw new SyntaxError('Unexpected token <')
            },
        })

        await expect(pingBackend()).rejects.toThrow('unexpected response')
    })

    it('sendContactMessage posts the payload and returns the response', async () => {
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => ({ message: 'Your message has been sent successfully.' }),
        } as Response)
        globalThis.fetch = fetchMock

        const payload = { name: 'Jane', email: 'jane@example.com', subject: 'Hi', message: 'Hello there' }
        const result = await sendContactMessage(payload)

        expect(result.message).toContain('sent successfully')
        expect(fetchMock).toHaveBeenCalledWith(
            expect.stringContaining('/api/contact'),
            expect.objectContaining({ method: 'POST', body: JSON.stringify(payload) }),
        )
    })

    it('parses complete server-sent events and keeps an unfinished one for later', () => {
        const buffer = `${sse({ type: 'delta', text: 'Hi' })}: comment\r\n\r\ndata: {broken\n\ndata: {"type":"done"`

        const { events, rest } = parseSseBuffer(buffer)

        expect(events).toEqual([{ type: 'delta', text: 'Hi' }])
        expect(rest).toBe('data: {"type":"done"')
    })

    it('streams answer pieces, even when an event is split across chunks', async () => {
        const body = sse({ type: 'delta', text: 'Ganesh ' }) + sse({ type: 'delta', text: 'builds.' })
        const done = sse({ type: 'done', source: 'llm', request_id: 'req-7' })
        globalThis.fetch = vi.fn().mockResolvedValue(streamingResponse([body.slice(0, 10), body.slice(10), done]))
        const pieces: string[] = []

        const result = await streamChatMessage('hi', [], (text) => pieces.push(text))

        expect(pieces).toEqual(['Ganesh ', 'builds.'])
        expect(result).toEqual({ answer: 'Ganesh builds.', source: 'llm', requestId: 'req-7', sources: [] })
        expect(globalThis.fetch).toHaveBeenCalledWith(
            expect.stringContaining('/api/chat/stream'),
            expect.objectContaining({ method: 'POST', body: JSON.stringify({ message: 'hi', history: [] }) }),
        )
    })

    it('passes on the sources event before the answer, keeping only safe on-site links', async () => {
        const sources = [
            { number: 1, title: 'JetSynthesys', section: 'Experience', url: '/experience#experience' },
            { number: 2, title: 'Evil', section: 'X', url: 'javascript:alert(1)' },
            { number: 3, title: 'External', section: 'X', url: 'https://example.com' },
        ]
        const chunks = [
            sse({ type: 'sources', sources }),
            sse({ type: 'delta', text: 'He was a Data Scientist [1].' }),
            sse({ type: 'done', source: 'llm', request_id: 'req-9' }),
        ]
        globalThis.fetch = vi.fn().mockResolvedValue(streamingResponse(chunks))
        const order: string[] = []

        const result = await streamChatMessage(
            'q',
            [],
            () => order.push('text'),
            (received) => order.push(`sources:${received.length}`),
        )

        expect(order).toEqual(['sources:1', 'text'])
        expect(result.sources).toEqual([sources[0]])
    })

    it('falls back to the X-Request-ID header when the done event has no request id', async () => {
        const chunks = [sse({ type: 'delta', text: 'ok' }), sse({ type: 'done', source: 'suggested' })]
        globalThis.fetch = vi.fn().mockResolvedValue(streamingResponse(chunks, { requestIdHeader: 'hdr-1' }))

        const result = await sendChatMessage('hi', [])

        expect(result.requestId).toBe('hdr-1')
    })

    it('reads the whole body at once when the response cannot be streamed', async () => {
        globalThis.fetch = vi.fn().mockResolvedValue({
            ok: true,
            status: 200,
            body: null,
            headers: { get: () => null },
            text: async () => sse({ type: 'delta', text: 'All at once' }) + sse({ type: 'done', source: 'mock' }),
        } as unknown as Response)

        const result = await sendChatMessage('hi', [])

        expect(result).toMatchObject({ answer: 'All at once', source: 'mock' })
    })

    it('turns an error event into a ChatStreamError with its message', async () => {
        const chunks = [sse({ type: 'delta', text: 'Part' }), sse({ type: 'error', message: 'Stopped.' })]
        globalThis.fetch = vi.fn().mockResolvedValue(streamingResponse(chunks))

        const error = await sendChatMessage('hi', []).catch((caught: unknown) => caught)

        expect(error).toBeInstanceOf(ChatStreamError)
        expect((error as Error).message).toBe('Stopped.')
    })

    it('treats a stream that ends without a done event as interrupted', async () => {
        globalThis.fetch = vi.fn().mockResolvedValue(streamingResponse([sse({ type: 'delta', text: 'Part' })]))

        await expect(sendChatMessage('hi', [])).rejects.toThrow(STREAM_INTERRUPTED_MESSAGE)
    })

    it('treats a connection lost mid-answer as interrupted, not as offline', async () => {
        globalThis.fetch = vi
            .fn()
            .mockResolvedValue(streamingResponse([sse({ type: 'delta', text: 'Part' })], { failAfter: 1 }))

        const error = await sendChatMessage('hi', []).catch((caught: unknown) => caught)

        expect(error).toBeInstanceOf(ChatStreamError)
    })

    it('reports an unreachable server when the stream fails before any text', async () => {
        globalThis.fetch = vi.fn().mockResolvedValue(streamingResponse([], { failAfter: 0 }))

        await expect(sendChatMessage('hi', [])).rejects.toThrow('Unable to reach the server')
    })

    it('reports a timeout when the chat stream is aborted', async () => {
        globalThis.fetch = vi.fn().mockRejectedValue(new DOMException('The operation was aborted', 'AbortError'))

        await expect(sendChatMessage('hi', [])).rejects.toThrow('timed out')
    })

    it('sendFeedback posts the rating', async () => {
        const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ recorded: true }) } as Response)
        globalThis.fetch = fetchMock
        const payload = { request_id: 'req-1', rating: 'up' as const, question: 'Q', answer: 'A' }

        await expect(sendFeedback(payload)).resolves.toEqual({ recorded: true })
        expect(fetchMock).toHaveBeenCalledWith(
            expect.stringContaining('/api/feedback'),
            expect.objectContaining({ method: 'POST', body: JSON.stringify(payload) }),
        )
    })
})
