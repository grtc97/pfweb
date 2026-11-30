import { Link } from 'react-router-dom'

import { isPlaceholder, shouldShowPlaceholders } from '../../content/placeholders'
import { HOME_PROJECTS, projectAnchorLink, type FeaturedProject } from '../../content/projects'
import { ExternalLink, Filled, visibleTags } from '../common/Placeholder'

/**
 * Projects to show. In production, a project whose outcome is still a
 * placeholder is left out entirely; in development everything is shown.
 */
export function visibleProjects(projects: FeaturedProject[], showPlaceholders: boolean): FeaturedProject[] {
    return showPlaceholders ? projects : projects.filter((project) => !isPlaceholder(project.outcome))
}

function ProjectCard({ project, showPlaceholders }: { project: FeaturedProject; showPlaceholders: boolean }) {
    const tags = visibleTags(project.tags, showPlaceholders)

    return (
        <article className="home-card home-project">
            <h3 className="home-card-title">{project.title}</h3>
            <p className="home-card-text">
                <Filled value={project.outcome} showPlaceholders={showPlaceholders} />
            </p>
            {project.metric && (showPlaceholders || !isPlaceholder(project.metric)) ? (
                <p className="home-project-metric">
                    <Filled value={project.metric} showPlaceholders={showPlaceholders} />
                </p>
            ) : null}
            {tags.length > 0 ? (
                <ul className="home-tags" aria-label="Tech stack">
                    {tags.map((tag) => (
                        <li key={tag} className={isPlaceholder(tag) ? 'home-tag home-todo' : 'home-tag'}>
                            {tag}
                        </li>
                    ))}
                </ul>
            ) : null}
            <div className="home-project-links">
                <Link
                    className="home-project-link"
                    to={projectAnchorLink(project)}
                    aria-label={`Read more about ${project.title}`}
                >
                    Read more →
                </Link>
                <ExternalLink href={project.liveUrl} label="Live demo" showPlaceholders={showPlaceholders} />
                <ExternalLink href={project.codeUrl} label="Code" showPlaceholders={showPlaceholders} />
            </div>
        </article>
    )
}

type FeaturedProjectsProps = {
    projects?: FeaturedProject[]
    showPlaceholders?: boolean
}

/** 2–3 clickable project cards with outcome, tech tags and links. */
export function FeaturedProjects({
    projects = HOME_PROJECTS,
    showPlaceholders = shouldShowPlaceholders(),
}: FeaturedProjectsProps) {
    const shown = visibleProjects(projects, showPlaceholders)
    if (shown.length === 0) {
        return null
    }

    return (
        <section className="home-section" aria-labelledby="featured-projects-heading">
            <h2 id="featured-projects-heading" className="home-section-heading">
                Featured projects
            </h2>
            <div className="home-card-grid">
                {shown.map((project) => (
                    <ProjectCard key={project.id} project={project} showPlaceholders={showPlaceholders} />
                ))}
            </div>
        </section>
    )
}
