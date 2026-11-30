import { useEffect } from 'react'

import { ContactForm } from '../components/ContactForm'
import { BUTTON_CLASS } from '../components/common/buttonStyles'
import { CONTACT_PAGE } from '../content/pages'
import { CONTACT_LINKS } from '../content/profile'

/** "Let's Connect": intro text (content/pages.ts), profile links (content/profile.ts) and the contact form. */
export function ContactPage() {
    useEffect(() => {
        document.title = CONTACT_PAGE.title
    }, [])

    return (
        <section id="contact" className="section-card contact-page" aria-labelledby="contact-heading">
            <div className="section-header">
                <h2 id="contact-heading">{CONTACT_PAGE.heading}</h2>
            </div>
            <div className="contact-content">
                {CONTACT_PAGE.intro.map((paragraph) => (
                    <p key={paragraph}>{paragraph}</p>
                ))}
                <div className="contact-links">
                    {CONTACT_LINKS.map((link) => (
                        <a
                            key={link.url}
                            href={link.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className={BUTTON_CLASS}
                        >
                            {link.label}
                            <span className="sr-only"> (opens in a new tab)</span>
                        </a>
                    ))}
                </div>
                <ContactForm />
            </div>
        </section>
    )
}
