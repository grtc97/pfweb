import { HIGHLIGHTS } from '../../content/home'

/** A single row of compact highlight tiles that wraps on small screens. */
export function HighlightsStrip() {
    return (
        <section className="home-highlights" aria-label="Highlights">
            <ul className="home-highlights-list">
                {HIGHLIGHTS.map((highlight) => (
                    <li key={highlight.value} className="home-highlight">
                        <span className="home-highlight-value">
                            {highlight.icon ? <span aria-hidden="true">{highlight.icon} </span> : null}
                            {highlight.value}
                        </span>
                        {highlight.label ? <span className="home-highlight-label">{highlight.label}</span> : null}
                    </li>
                ))}
            </ul>
        </section>
    )
}
