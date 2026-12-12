import { Fragment } from 'react'

import { parseMessage, type InlineSegment } from '../services/messageFormat'
import type { ChatSourceRef } from '../types/portfolio'
import { SiteLink } from './SiteLink'

type CitationOptions = {
    /** Sources the answer may cite, by number (RAG answers only). */
    sources?: ChatSourceRef[]
    /** Called when a citation link is followed (e.g. to tuck the chat away on phones). */
    onNavigate?: () => void
}

function renderCitation(segment: InlineSegment, key: number, { sources, onNavigate }: CitationOptions) {
    const source = sources?.find((item) => item.number === segment.citation)
    if (!source) {
        // No matching source (or not a RAG answer): keep the marker as plain text.
        return <Fragment key={key}>{segment.text}</Fragment>
    }
    return (
        <sup key={key} className="chat-cite">
            <SiteLink
                to={source.url}
                title={source.title}
                aria-label={`Source ${source.number}: ${source.title}`}
                onClick={onNavigate}
            >
                {source.number}
            </SiteLink>
        </sup>
    )
}

function renderSegments(segments: InlineSegment[], options: CitationOptions) {
    return segments.map((segment, index) => {
        if (segment.citation !== undefined) {
            return renderCitation(segment, index, options)
        }
        if (segment.href) {
            // Opens in a new tab; noopener/noreferrer stop the new page from
            // controlling or seeing this one.
            return (
                <a key={index} href={segment.href} target="_blank" rel="noopener noreferrer">
                    {segment.text}
                </a>
            )
        }
        return segment.bold ? (
            <strong key={index}>{segment.text}</strong>
        ) : (
            <Fragment key={index}>{segment.text}</Fragment>
        )
    })
}

type FormattedMessageProps = CitationOptions & { text: string }

/**
 * Renders a chatbot answer with its light Markdown (lists, line breaks, bold, links)
 * as real elements, and "[n]" citations as small links to the cited page.
 * Text only ever becomes React text nodes — never HTML — so model output
 * can't inject markup, and citation links come only from the backend's
 * source list (on-site paths), never from the model's text.
 */
export function FormattedMessage({ text, sources, onNavigate }: FormattedMessageProps) {
    const blocks = parseMessage(text)
    const options = { sources, onNavigate }

    return (
        <>
            {blocks.map((block, index) => {
                if (block.type === 'heading') {
                    return (
                        <p key={index} className="chat-heading">
                            <strong>{renderSegments(block.segments, options)}</strong>
                        </p>
                    )
                }
                if (block.type === 'list') {
                    const List = block.ordered ? 'ol' : 'ul'
                    return (
                        <List key={index}>
                            {block.items.map((item, itemIndex) => (
                                <li key={itemIndex}>{renderSegments(item, options)}</li>
                            ))}
                        </List>
                    )
                }
                return (
                    <p key={index}>
                        {block.lines.map((line, lineIndex) => (
                            <Fragment key={lineIndex}>
                                {lineIndex > 0 ? <br /> : null}
                                {renderSegments(line, options)}
                            </Fragment>
                        ))}
                    </p>
                )
            })}
        </>
    )
}

type AnswerSourcesProps = {
    /** Only the sources the answer cites (see citedSources). */
    sources: ChatSourceRef[]
    onNavigate?: () => void
}

/** "Sources" row under a finished RAG answer: one small chip per cited page. */
export function AnswerSources({ sources, onNavigate }: AnswerSourcesProps) {
    if (!sources.length) {
        return null
    }
    return (
        <div className="chat-sources" aria-label="Sources">
            <span className="chat-sources-label">Sources</span>
            {sources.map((source) => (
                <SiteLink
                    key={source.number}
                    to={source.url}
                    className="chat-source-chip"
                    title={source.section ? `${source.section}: ${source.title}` : source.title}
                    onClick={onNavigate}
                >
                    <span className="chat-source-number">{source.number}</span>
                    {source.title}
                </SiteLink>
            ))}
        </div>
    )
}
