import { useEffect } from 'react'

import { ChatInvite } from '../components/home/ChatInvite'
import { FeaturedProjects } from '../components/home/FeaturedProjects'
import { HighlightsStrip } from '../components/home/HighlightsStrip'
import { HiringCta } from '../components/home/HiringCta'
import { HomeHero } from '../components/home/HomeHero'
import { WhatIBring } from '../components/home/WhatIBring'
import { PAGE_TITLE } from '../content/home'

/** Home: hero, highlights, capabilities, featured projects and hiring CTA.
 *  All text and links live in src/content/home.ts and src/content/projects.ts. */
export function HomePage() {
    useEffect(() => {
        document.title = PAGE_TITLE
    }, [])

    return (
        <div className="home">
            <HomeHero />
            <ChatInvite />
            <HighlightsStrip />
            <WhatIBring />
            <FeaturedProjects />
            <HiringCta />
        </div>
    )
}
