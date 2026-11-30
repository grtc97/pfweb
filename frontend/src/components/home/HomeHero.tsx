import { Link } from 'react-router-dom'

import { HERO } from '../../content/home'
import { BUTTON_CLASS } from '../common/buttonStyles'
import { SocialLinks } from './SocialLinks'

/** Top of the Home page: the page's only h1, positioning and main actions. */
export function HomeHero() {
    const { buttons } = HERO

    return (
        <header className="home-hero">
            <h1 className="home-name">{HERO.name}</h1>
            <p className="home-title">{HERO.title}</p>
            <p className="home-value">{HERO.valueStatement}</p>
            <p className="home-positioning">
                <span aria-hidden="true">📍 </span>
                {HERO.location} · {HERO.positioning}
            </p>

            <div className="home-actions">
                <Link className={BUTTON_CLASS} to={buttons.primary.href}>
                    {buttons.primary.label}
                </Link>
                <Link className={BUTTON_CLASS} to={buttons.projects.href}>
                    {buttons.projects.label}
                </Link>
                <Link className={BUTTON_CLASS} to={buttons.contact.href}>
                    {buttons.contact.label}
                </Link>
                <SocialLinks />
            </div>
        </header>
    )
}
