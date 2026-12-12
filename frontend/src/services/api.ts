import { sanitizeSources } from './citations'
import { logError } from './logger'
import type {
    ChatMessage,
    ChatSource,
    ChatSourceRef,
    ChatStreamResult,
    ContactMessage,
    ContactResponse,
    FeedbackPayload,
    HealthResponse,
} from '../types/portfolio'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'
const REQUEST_TIMEOUT_MS = 60000
/** A streamed answer may take longer than one request: the backend can try a
 *  second model before it answers, so the whole stream gets this long. */
export const CHAT_STREAM_TIMEOUT_MS = 120000
const REQUEST_ID_HEADER = 'X-Request-ID'

export const RATE_LIMIT_MESSAGE = "You're sending messages too quickly. Please wait a minute and try again."

export const STREAM_INTERRUPTED_MESSAGE = 'The answer was interrupted. Please try again.'

/** An error response from the backend (the server was reachable). */
export class ApiError extends Error {
    readonly status: number

    constructor(message: string, status: number) {
        super(message)
        this.name = 'ApiError'
        this.status = status
    }
}

type ApiErrorPayload = {
    detail?: string | Array<{ msg?: string }>
}

function formatApiError(payload: ApiErrorPayload, fallback: string): string {
    if (Array.isArray(payload.detail)) {
        return (
            payload.detail
                .map((item) => item.msg)
                .filter(Boolean)
                .join(', ') || fallback
        )
    }

    if (typeof payload.detail === 'string') {
        return payload.detail
    }

    return fallback
}

/** A friendly error for a request that never got a response. */
function describeFetchFailure(error: unknown, path: string, timeoutMs: number): Error {
    if (error instanceof DOMException && error.name === 'AbortError') {
        logError(`Request to ${path} timed out after ${timeoutMs}ms`, error)
        return new Error('The request timed out. Please try again.', { cause: error })
    }
    logError(`Network error calling ${path}`, error)
    return new Error('Unable to reach the server. Please check your connection and try again.', { cause: error })
}

async function fetchWithTimeout(path: string, options: RequestInit | undefined): Promise<Response> {
    const controller = new AbortController()
    const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

    try {
        return await fetch(`${API_BASE_URL}${path}`, { ...options, signal: controller.signal })
    } catch (error) {
        throw describeFetchFailure(error, path, REQUEST_TIMEOUT_MS)
    } finally {
        clearTimeout(timeoutId)
    }
}

async function parseJsonResponse<T>(
    response: Response,
    path: string,
    fallbackErrorMessage: string,
): Promise<T & ApiErrorPayload> {
    try {
        return (await response.json()) as T & ApiErrorPayload
    } catch (error) {
        logError(`Non-JSON response from ${path}`, error)
        if (!response.ok) {
            throw new Error(fallbackErrorMessage, { cause: error })
        }
        throw new Error('Received an unexpected response from the server.', { cause: error })
    }
}

/** Throw an ApiError with the friendliest message an error response allows. */
async function throwResponseError(response: Response, path: string, fallbackErrorMessage: string): Promise<never> {
    const data = await parseJsonResponse<object>(response, path, fallbackErrorMessage)
    // 429 comes from the rate limiter as {"error": "..."}, not {"detail": ...},
    // so it needs its own friendly message.
    const message = response.status === 429 ? RATE_LIMIT_MESSAGE : formatApiError(data ?? {}, fallbackErrorMessage)
    logError(`${path} returned ${response.status}`, message)
    throw new ApiError(message, response.status)
}

async function apiRequest<T>(path: string, options: RequestInit | undefined, fallbackErrorMessage: string): Promise<T> {
    const response = await fetchWithTimeout(path, options)
    if (!response.ok) {
        return throwResponseError(response, path, fallbackErrorMessage)
    }
    return (await parseJsonResponse<T>(response, path, fallbackErrorMessage)) as T
}

/** One event from the chat stream (see backend app/api/routes/chat.py). */
export type ChatStreamEvent =
    | { type: 'sources'; sources: unknown }
    | { type: 'delta'; text: string }
    | { type: 'done'; source?: ChatSource; request_id?: string }
    | { type: 'error'; message?: string }

/** The stream broke off after it started (the backend itself was reachable). */
export class ChatStreamError extends Error {
    constructor(message: string = STREAM_INTERRUPTED_MESSAGE) {
        super(message)
        this.name = 'ChatStreamError'
    }
}

/** Split server-sent-event text into complete events. ``rest`` is a trailing,
 *  still-incomplete event to keep for the next chunk. Malformed events are
 *  skipped. */
export function parseSseBuffer(buffer: string): { events: ChatStreamEvent[]; rest: string } {
    const blocks = buffer.replace(/\r\n/g, '\n').split('\n\n')
    const rest = blocks.pop() ?? ''
    const events: ChatStreamEvent[] = []
    for (const block of blocks) {
        const data = block
            .split('\n')
            .filter((line) => line.startsWith('data:'))
            .map((line) => line.slice(5).trimStart())
            .join('\n')
        if (!data) {
            continue
        }
        try {
            events.push(JSON.parse(data) as ChatStreamEvent)
        } catch (error) {
            logError('Skipping a malformed chat stream event', error)
        }
    }
    return { events, rest }
}

type StreamOutcome = { done: boolean; source?: ChatSource; requestId?: string; sources?: ChatSourceRef[] }

type StreamHandlers = {
    onText: (text: string) => void
    onSources?: (sources: ChatSourceRef[]) => void
}

/** Apply parsed events: pass text and sources on, remember the end, throw on an error event. */
function applyStreamEvents(events: ChatStreamEvent[], handlers: StreamHandlers, outcome: StreamOutcome): void {
    const { onText, onSources } = handlers
    for (const event of events) {
        if (event.type === 'sources') {
            outcome.sources = sanitizeSources(event.sources)
            onSources?.(outcome.sources)
        } else if (event.type === 'delta') {
            onText(event.text)
        } else if (event.type === 'done') {
            outcome.done = true
            outcome.source = event.source
            outcome.requestId = event.request_id
        } else if (event.type === 'error') {
            throw new ChatStreamError(event.message || STREAM_INTERRUPTED_MESSAGE)
        }
    }
}

/** Read the whole event stream from a response body. */
async function readChatStream(response: Response, handlers: StreamHandlers): Promise<StreamOutcome> {
    const outcome: StreamOutcome = { done: false }
    if (!response.body) {
        // No streaming support: the whole body arrives at once.
        applyStreamEvents(parseSseBuffer(`${await response.text()}\n\n`).events, handlers, outcome)
        return outcome
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    for (;;) {
        const { value, done } = await reader.read()
        buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })
        const parsed = parseSseBuffer(done ? `${buffer}\n\n` : buffer)
        buffer = parsed.rest
        applyStreamEvents(parsed.events, handlers, outcome)
        if (done) {
            return outcome
        }
    }
}

/** Ask the chatbot a question and receive the answer as it is written.
 *  ``onText`` gets each new piece; ``onSources`` gets the numbered sources
 *  (RAG mode) before the first piece; the promise resolves once the answer is
 *  complete. Throws ApiError for an error response, ChatStreamError if the
 *  answer breaks off part-way, or a plain Error if the server is unreachable. */
export async function streamChatMessage(
    message: string,
    history: ChatMessage[],
    onText: (text: string) => void,
    onSources?: (sources: ChatSourceRef[]) => void,
): Promise<ChatStreamResult> {
    const path = '/api/chat/stream'
    const controller = new AbortController()
    const timeoutId = setTimeout(() => controller.abort(), CHAT_STREAM_TIMEOUT_MS)
    let answer = ''

    try {
        const response = await fetch(`${API_BASE_URL}${path}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
            body: JSON.stringify({ message, history }),
            signal: controller.signal,
        })
        if (!response.ok) {
            return await throwResponseError(response, path, 'Unable to reach the chatbot')
        }
        const outcome = await readChatStream(response, {
            onText: (text) => {
                answer += text
                onText(text)
            },
            onSources,
        })
        if (!outcome.done) {
            throw new ChatStreamError()
        }
        const requestId = outcome.requestId || response.headers?.get(REQUEST_ID_HEADER) || undefined
        return { answer, source: outcome.source, requestId, sources: outcome.sources ?? [] }
    } catch (error) {
        if (error instanceof ApiError || error instanceof ChatStreamError) {
            throw error
        }
        if (answer) {
            // The connection dropped after part of the answer arrived.
            logError(`${path} stream broke off`, error)
            throw new ChatStreamError()
        }
        throw describeFetchFailure(error, path, CHAT_STREAM_TIMEOUT_MS)
    } finally {
        clearTimeout(timeoutId)
    }
}

/** Record a visitor's thumbs up/down on one answer. */
export async function sendFeedback(payload: FeedbackPayload): Promise<{ recorded: boolean }> {
    return apiRequest<{ recorded: boolean }>(
        '/api/feedback',
        {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        },
        'Unable to send feedback',
    )
}

export async function sendContactMessage(payload: ContactMessage): Promise<ContactResponse> {
    return apiRequest<ContactResponse>(
        '/api/contact',
        {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify(payload),
        },
        'Unable to send your message',
    )
}

export async function pingBackend(): Promise<HealthResponse> {
    return apiRequest<HealthResponse>('/api/health', undefined, 'Backend health check failed')
}
