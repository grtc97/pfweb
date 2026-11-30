import { Link } from 'react-router-dom'

import { CONTACT_EMAIL, EXPERIENCE_LINK, HIRING_CTA, SOCIAL_LINKS } from '../../content/home'
import { isPlaceholder, shouldShowPlaceholders } from '../../content/placeholders'
import { BUTTON_CLASS } from '../common/buttonStyles'

type HiringCtaProps = {
    email?: string
    showPlaceholders?: boolean
}

/** Closing call to action for hiring managers (Home only). */
export function HiringCta({ email = CONTACT_EMAIL, showPlaceholders = shouldShowPlaceholders() }: HiringCtaProps) {
    const emailIsPlaceholder = isPlaceholder(email)

    return (
        <section className="home-cta" aria-labelledby="hiring-cta-heading">
            <h2 id="hiring-cta-heading" className="home-cta-heading">
                {HIRING_CTA.heading}
            </h2>
            <div className="home-cta-actions">
                {!emailIsPlaceholder ? (
                    <a className={BUTTON_CLASS} href={`mailto:${email}`}>
                        {HIRING_CTA.emailLabel}
                    </a>
                ) : showPlaceholders && email ? (
                    <span className="home-button home-todo">{`${HIRING_CTA.emailLabel}: ${email}`}</span>
                ) : null}
                <a className={BUTTON_CLASS} href={SOCIAL_LINKS.linkedin} target="_blank" rel="noopener noreferrer">
                    {HIRING_CTA.linkedinLabel}
                    <span className="sr-only"> (opens in a new tab)</span>
                </a>
                <Link className={BUTTON_CLASS} to={EXPERIENCE_LINK}>
                    {HIRING_CTA.experienceLabel}
                </Link>
            </div>
        </section>
    )
}
