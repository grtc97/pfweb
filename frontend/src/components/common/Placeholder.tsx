import { isPlaceholder } from '../../content/placeholders'

type FilledProps = { value: string | undefined; showPlaceholders: boolean }

/** A content value; a "TODO" placeholder is highlighted in dev and omitted in production. */
export function Filled({ value, showPlaceholders }: FilledProps) {
    if (!value) {
        return null
    }
    if (isPlaceholder(value)) {
        return showPlaceholders ? <span className="home-todo">{value}</span> : null
    }
    return <>{value}</>
}

type ExternalLinkProps = { href?: string; label: string; showPlaceholders: boolean; className?: string }

/** A new-tab link, or a highlighted placeholder (dev) / nothing (production) if the URL isn't set. */
export function ExternalLink({ href, label, showPlaceholders, className = 'home-project-link' }: ExternalLinkProps) {
    if (!href) {
        return null
    }
    if (isPlaceholder(href)) {
        return showPlaceholders ? <span className="home-todo">{href}</span> : null
    }
    return (
        <a className={className} href={href} target="_blank" rel="noopener noreferrer">
            {label}
            <span className="sr-only"> (opens in a new tab)</span>
        </a>
    )
}

/** Tags to show: placeholder tags only in dev. */
export function visibleTags(tags: string[], showPlaceholders: boolean): string[] {
    return tags.filter((tag) => showPlaceholders || !isPlaceholder(tag))
}
