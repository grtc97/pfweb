import { useEffect } from 'react'

import { ClosingCta } from '../components/common/ClosingCta'
import { visibleProjects } from '../components/home/FeaturedProjects'
import { ProjectDetailCard } from '../components/projects/ProjectDetailCard'
import { PROJECTS_PAGE } from '../content/pages'
import { shouldShowPlaceholders } from '../content/placeholders'
import { FEATURED_PROJECTS, type FeaturedProject } from '../content/projects'
import { openChatbot } from '../services/chatbotControl'

type ProjectsPageProps = {
    projects?: FeaturedProject[]
    showPlaceholders?: boolean
}

/** All projects with details and links. Data: src/content/projects.ts; text: src/content/pages.ts. */
export function ProjectsPage({
    projects = FEATURED_PROJECTS,
    showPlaceholders = shouldShowPlaceholders(),
}: ProjectsPageProps) {
    const { cta } = PROJECTS_PAGE
    const shown = visibleProjects(projects, showPlaceholders)

    useEffect(() => {
        document.title = PROJECTS_PAGE.title
    }, [])

    return (
        <div className="projects-page">
            <section id="projects" className="xp-section" aria-labelledby="projects-heading">
                <h2 id="projects-heading" className="xp-section-heading">
                    {PROJECTS_PAGE.heading}
                </h2>
                <p className="pj-intro">{PROJECTS_PAGE.intro}</p>
                <div className="pj-list">
                    {shown.map((project) => (
                        <ProjectDetailCard key={project.id} project={project} showPlaceholders={showPlaceholders} />
                    ))}
                </div>
            </section>

            <ClosingCta
                headingId="projects-cta-heading"
                heading={cta.heading}
                actions={[
                    { kind: 'button', label: cta.assistantLabel, onClick: () => openChatbot() },
                    { kind: 'route', label: cta.contact.label, to: cta.contact.href },
                    { kind: 'route', label: cta.experience.label, to: cta.experience.href },
                ]}
            />
        </div>
    )
}
