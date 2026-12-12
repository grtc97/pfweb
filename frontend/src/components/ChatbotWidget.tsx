import { FormEvent, useEffect, useMemo, useRef, useState } from 'react'

import { ApiError, ChatStreamError, pingBackend, sendFeedback, streamChatMessage } from '../services/api'
import { AnswerSources, FormattedMessage } from './FormattedMessage'
import { citedSources } from '../services/citations'
import { logError } from '../services/logger'
import type { ChatMessage, ChatSource, ChatSourceRef, FeedbackRating } from '../types/portfolio'

const SUGGESTED_PROMPTS = [
    'Are you looking for a new full-time role?',
    'What AI projects have you built?',
    'Tell me about your experience with RAG and chatbots.',
]

/** A message as shown in the chat window. ``kind`` separates real answers
 *  (which can be rated and are sent back as history) from the greeting and
 *  error notices (which are neither). */
export type DisplayMessage = ChatMessage & {
    id: number
    kind: 'greeting' | 'question' | 'answer' | 'error'
    /** For answers: the question it answers, sent along with a rating. */
    question?: string
    source?: ChatSource
    requestId?: string
    feedback?: FeedbackRating
    /** Numbered sources behind a RAG answer; "[n]" in the text links to them. */
    sources?: ChatSourceRef[]
}

const GREETING_MESSAGE: DisplayMessage = {
    id: 0,
    kind: 'greeting',
    role: 'assistant',
    content: "Hi! I'm Ganesh's AI assistant. Ask me anything about his experience, projects, skills, or education!",
}

/** Earlier messages sent with each question (matches the backend, which uses 10). */
export const MAX_HISTORY_MESSAGES = 10

/** Shown under the chat form. */
export const PRIVACY_NOTE = "AI answers can be wrong. Please don't share personal data."

/** Answers from these sources are fixed notices, so they get no rating buttons. */
const UNRATED_SOURCES: ReadonlySet<ChatSource> = new Set(['guard', 'fallback', 'small_talk'])

/** Recent conversation to send as context: only questions and answers (no
 *  greeting or error notices), at most MAX_HISTORY_MESSAGES, so long chats
 *  never hit the backend's history limit and don't waste tokens. */
export function buildHistory(messages: DisplayMessage[]): ChatMessage[] {
    return messages
        .filter((message) => message.kind === 'question' || message.kind === 'answer')
        .slice(-MAX_HISTORY_MESSAGES)
        .map(({ role, content }) => ({ role, content }))
}

function canRate(message: DisplayMessage): boolean {
    return message.kind === 'answer' && Boolean(message.requestId) && !UNRATED_SOURCES.has(message.source ?? 'llm')
}

type BackendStatus = 'checking' | 'online' | 'degraded' | 'offline'

const MOBILE_BREAKPOINT_QUERY = '(max-width: 1024px)'

/** Desktop: the chat starts minimized and opens itself this long after load. */
export const AUTO_OPEN_DELAY_MS = 500

function ThumbIcon({ direction }: { direction: 'up' | 'down' }) {
    // Material Design "thumb up" / "thumb down" glyphs.
    const path =
        direction === 'up'
            ? 'M1 21h4V9H1v12zm22-11c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59C7.22 7.95 7 8.45 7 9v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z'
            : 'M15 3H6c-.83 0-1.54.5-1.84 1.22l-3.02 7.05c-.09.23-.14.47-.14.73v2c0 1.1.9 2 2 2h6.31l-.95 4.57-.03.32c0 .41.17.79.44 1.06L9.83 23l6.59-6.59c.36-.36.58-.86.58-1.41V5c0-1.1-.9-2-2-2zm4 0v12h4V3h-4z'
    return (
        <svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor" aria-hidden="true">
            <path d={path} />
        </svg>
    )
}

type AnswerFeedbackProps = {
    feedback?: FeedbackRating
    onRate: (rating: FeedbackRating) => void
}

/** Thumbs up/down under an answer; after a vote both lock and a thank-you shows. */
function AnswerFeedback({ feedback, onRate }: AnswerFeedbackProps) {
    const options: Array<{ rating: FeedbackRating; label: string }> = [
        { rating: 'up', label: 'Helpful' },
        { rating: 'down', label: 'Not helpful' },
    ]
    return (
        <div className="chat-feedback">
            {feedback ? <span className="chat-feedback-thanks">Thanks for the feedback</span> : null}
            {options.map(({ rating, label }) => (
                <button
                    key={rating}
                    type="button"
                    className={`chat-feedback-button${feedback === rating ? ' is-selected' : ''}`}
                    aria-label={label}
                    aria-pressed={feedback === rating}
                    title={label}
                    disabled={Boolean(feedback)}
                    onClick={() => onRate(rating)}
                >
                    <ThumbIcon direction={rating} />
                </button>
            ))}
        </div>
    )
}

function describeChatError(error: unknown): string {
    return error instanceof Error ? error.message : 'The chatbot is unavailable right now. Please try again.'
}

function isMobileViewport(): boolean {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
        return false
    }
    return window.matchMedia(MOBILE_BREAKPOINT_QUERY).matches
}

type ChatbotWidgetProps = {
    /** Delay before the chat opens itself on desktop (overridable for tests). */
    autoOpenDelayMs?: number
}

export function ChatbotWidget({ autoOpenDelayMs = AUTO_OPEN_DELAY_MS }: ChatbotWidgetProps = {}) {
    const [input, setInput] = useState('')
    const [isLoading, setIsLoading] = useState(false)
    // Always starts minimized so the portfolio is what visitors see first.
    // On desktop it then opens itself after a short delay (see the effect
    // below); on mobile it stays collapsed into the floating "Chat" button,
    // because the open chat is a full-screen takeover there.
    const [isMinimized, setIsMinimized] = useState(true)
    const [backendStatus, setBackendStatus] = useState<BackendStatus>('checking')
    const [messages, setMessages] = useState<DisplayMessage[]>([GREETING_MESSAGE])
    // The answer currently being streamed in (no rating buttons until it ends).
    const [streamingId, setStreamingId] = useState<number | null>(null)
    const messagesEndRef = useRef<HTMLDivElement | null>(null)
    const nextIdRef = useRef(1)

    const nextId = () => nextIdRef.current++

    const canSend = useMemo(() => input.trim().length > 0 && !isLoading, [input, isLoading])

    useEffect(() => {
        pingBackend()
            .then((health) => {
                setBackendStatus(health.status === 'ok' ? 'online' : 'degraded')
            })
            .catch((error: unknown) => {
                logError('Backend health check failed', error)
                setBackendStatus('offline')
            })
    }, [])

    useEffect(() => {
        if (isMobileViewport()) {
            return undefined
        }
        const timerId = window.setTimeout(() => setIsMinimized(false), autoOpenDelayMs)
        return () => window.clearTimeout(timerId)
    }, [autoOpenDelayMs])

    useEffect(() => {
        messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
    }, [messages, isLoading])

    const submitQuestion = async (question: string) => {
        const trimmed = question.trim()
        if (!trimmed || isLoading) {
            return
        }

        const history = buildHistory(messages)
        const answerId = nextId()
        let answerText = ''
        let answerSources: ChatSourceRef[] = []
        let started = false
        const updateAnswer = (changes: Partial<DisplayMessage>) =>
            setMessages((current) =>
                current.map((message) => (message.id === answerId ? { ...message, ...changes } : message)),
            )

        setMessages((current) => [...current, { id: nextId(), kind: 'question', role: 'user', content: trimmed }])
        setInput('')
        setIsLoading(true)

        try {
            const result = await streamChatMessage(
                trimmed,
                history,
                (text) => {
                    answerText += text
                    if (started) {
                        updateAnswer({ content: answerText })
                        return
                    }
                    // First piece: the answer bubble replaces "Thinking...".
                    started = true
                    setStreamingId(answerId)
                    setMessages((current) => [
                        ...current,
                        {
                            id: answerId,
                            kind: 'answer',
                            role: 'assistant',
                            content: answerText,
                            question: trimmed,
                            sources: answerSources,
                        },
                    ])
                },
                (sources) => {
                    // Arrives before the first piece of the answer (RAG mode only).
                    answerSources = sources
                },
            )
            if (started) {
                updateAnswer({ source: result.source, requestId: result.requestId, sources: result.sources })
            } else {
                setMessages((current) => [
                    ...current,
                    {
                        id: answerId,
                        kind: 'answer',
                        role: 'assistant',
                        content: result.answer || 'I could not generate a response. Please try again.',
                        question: trimmed,
                        source: result.source,
                        requestId: result.requestId,
                        sources: result.sources,
                    },
                ])
            }
            // A fallback answer means the AI is off or over its daily limit.
            setBackendStatus(result.source === 'fallback' ? 'degraded' : 'online')
        } catch (error) {
            logError('Chat request failed', error)
            if (started) {
                // Keep what already arrived and say it is incomplete.
                updateAnswer({ kind: 'error', content: `${answerText}\n\n(${describeChatError(error)})` })
            } else {
                setMessages((current) => [
                    ...current,
                    { id: answerId, kind: 'error', role: 'assistant', content: describeChatError(error) },
                ])
            }
            // Rate-limited or cut off mid-answer both mean the backend is up,
            // so only a failure to reach it shows Offline.
            const backendReachable =
                (error instanceof ApiError && error.status === 429) || error instanceof ChatStreamError
            if (!backendReachable) {
                setBackendStatus('offline')
            }
        } finally {
            setIsLoading(false)
            setStreamingId(null)
        }
    }

    const handleFeedback = (message: DisplayMessage, rating: FeedbackRating) => {
        if (!message.requestId || message.feedback) {
            return
        }
        setMessages((current) => current.map((item) => (item.id === message.id ? { ...item, feedback: rating } : item)))
        sendFeedback({
            request_id: message.requestId,
            rating,
            source: message.source,
            question: message.question ?? '',
            answer: message.content,
        }).catch((error: unknown) => logError('Feedback request failed', error))
    }

    const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
        event.preventDefault()
        await submitQuestion(input)
    }

    // On phones the open chat covers the page, so following a citation tucks
    // it away to show the page; on desktop the page changes beside the chat.
    const handleSourceNavigate = () => {
        if (isMobileViewport()) {
            setIsMinimized(true)
        }
    }

    const handleClear = () => {
        setMessages([GREETING_MESSAGE])
        setInput('')
    }

    // Minimize is one-way: it always collapses the window. Restoring only
    // happens via the maximize button (or the header title), never by
    // clicking minimize again.
    const handleMinimize = () => {
        setIsMinimized(true)
    }

    // Maximize brings a minimized chat back, keeping whatever conversation is
    // currently loaded (a plain minimize keeps it; a close already cleared
    // it). Also used as the header title's click handler, and is a harmless
    // no-op when the chat is already showing.
    const handleMaximize = () => {
        setIsMinimized(false)
    }

    // Close resets the conversation and tucks the window away minimized,
    // ready to be reopened (via maximize, or the header title) for a fresh chat.
    const handleClose = () => {
        setMessages([GREETING_MESSAGE])
        setInput('')
        setIsMinimized(true)
    }

    const statusLabel =
        backendStatus === 'online'
            ? 'Live'
            : backendStatus === 'degraded'
              ? 'Limited'
              : backendStatus === 'offline'
                ? 'Offline'
                : 'Checking'

    const shellClassName = `chatbot-shell${isMinimized ? ' chatbot-minimized' : ''}`

    return (
        <div className={shellClassName}>
            <section
                className={`chatbot-panel${isMinimized ? ' chatbot-panel-minimized' : ''}`}
                aria-label="Portfolio chatbot"
            >
                {isMinimized ? (
                    <button type="button" className="chatbot-fab" aria-label="Open chatbot" onClick={handleMaximize}>
                        <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true">
                            <path d="M4 4h16a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H9l-4 4v-4H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z" />
                        </svg>
                        <span className="chatbot-fab-label">Chat</span>
                    </button>
                ) : null}

                <div className="chatbot-header">
                    <div className="chatbot-title-wrapper">
                        <button type="button" className="chatbot-title-button" onClick={handleMaximize}>
                            Chat with Ganesh's AI Assistant
                        </button>
                    </div>
                    <div className="chatbot-header-actions">
                        <div className="chatbot-header-actions-row">
                            <span className={`status-pill status-${backendStatus}`}>{statusLabel}</span>
                            <button type="button" className="chatbot-clear-button" onClick={handleClear}>
                                Clear
                            </button>
                            <div className="chatbot-controls">
                                <button
                                    type="button"
                                    className="chatbot-control-button"
                                    aria-label="Minimize chat"
                                    onClick={handleMinimize}
                                >
                                    &minus;
                                </button>
                                <button
                                    type="button"
                                    className="chatbot-control-button"
                                    aria-label="Maximize chat"
                                    onClick={handleMaximize}
                                >
                                    &#9633;
                                </button>
                                <button
                                    type="button"
                                    className="chatbot-control-button"
                                    aria-label="Close chat"
                                    onClick={handleClose}
                                >
                                    &times;
                                </button>
                            </div>
                        </div>
                    </div>
                </div>

                {!isMinimized ? (
                    <>
                        <div className="chatbot-messages" aria-live="polite">
                            {messages.map((message) => (
                                <div key={message.id} className={`chat-bubble ${message.role}`}>
                                    {message.role === 'assistant' ? (
                                        <FormattedMessage
                                            text={message.content}
                                            sources={message.sources}
                                            onNavigate={handleSourceNavigate}
                                        />
                                    ) : (
                                        message.content
                                    )}
                                    {message.kind === 'answer' && message.id !== streamingId ? (
                                        <AnswerSources
                                            sources={citedSources(message.content, message.sources)}
                                            onNavigate={handleSourceNavigate}
                                        />
                                    ) : null}
                                    {canRate(message) && message.id !== streamingId ? (
                                        <AnswerFeedback
                                            feedback={message.feedback}
                                            onRate={(rating) => handleFeedback(message, rating)}
                                        />
                                    ) : null}
                                </div>
                            ))}
                            {isLoading && streamingId === null ? (
                                <div className="chat-bubble assistant">Thinking...</div>
                            ) : null}
                            <div ref={messagesEndRef} />
                        </div>

                        <div className="suggested-prompts" aria-label="Suggested questions">
                            {SUGGESTED_PROMPTS.map((prompt) => (
                                <button
                                    key={prompt}
                                    type="button"
                                    className="prompt-chip"
                                    disabled={isLoading}
                                    onClick={() => submitQuestion(prompt)}
                                >
                                    {prompt}
                                </button>
                            ))}
                        </div>

                        <form className="chatbot-form" onSubmit={handleSubmit}>
                            <label className="sr-only" htmlFor="chatbot-input">
                                Ask a question about Ganesh
                            </label>
                            <textarea
                                id="chatbot-input"
                                value={input}
                                onChange={(event) => setInput(event.target.value)}
                                onKeyDown={(event) => {
                                    if (event.key === 'Enter' && !event.shiftKey) {
                                        event.preventDefault()
                                        void submitQuestion(input)
                                    }
                                }}
                                placeholder="Ask about projects, skills, or contact details"
                                rows={2}
                            />
                            <button className="primary-button" type="submit" disabled={!canSend}>
                                Send
                            </button>
                        </form>
                        <p className="chatbot-privacy-note">{PRIVACY_NOTE}</p>
                    </>
                ) : null}
            </section>
        </div>
    )
}
