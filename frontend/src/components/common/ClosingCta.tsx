import { Link } from 'react-router-dom'

import { BUTTON_CLASS } from './buttonStyles'

export type CtaAction =
    | { kind: 'route'; label: string; to: string }
    | { kind: 'external'; label: string; href: string }
    | { kind: 'button'; label: string; onClick: () => void }

type ClosingCtaProps = {
    headingId: string
    heading: string
    /** All actions share the site's one button style (BUTTON_CLASS). */
    actions: CtaAction[]
}

function CtaButton({ action }: { action: CtaAction }) {
    if (action.kind === 'route') {
        return (
            <Link className={BUTTON_CLASS} to={action.to}>
                {action.label}
            </Link>
        )
    }
    if (action.kind === 'external') {
        return (
            <a className={BUTTON_CLASS} href={action.href} target="_blank" rel="noopener noreferrer">
                {action.label}
                <span className="sr-only"> (opens in a new tab)</span>
            </a>
        )
    }
    return (
        <button type="button" className={BUTTON_CLASS} onClick={action.onClick}>
            {action.label}
        </button>
    )
}

/** A closing call-to-action box: a heading and a row of buttons. */
export function ClosingCta({ headingId, heading, actions }: ClosingCtaProps) {
    return (
        <section className="home-cta" aria-labelledby={headingId}>
            <h2 id={headingId} className="home-cta-heading">
                {heading}
            </h2>
            <div className="home-cta-actions">
                {actions.map((action) => (
                    <CtaButton key={action.label} action={action} />
                ))}
            </div>
        </section>
    )
}
