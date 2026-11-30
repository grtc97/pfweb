import { isPlaceholder } from '../../content/placeholders'
import type { FeaturedProject } from '../../content/projects'
import { openChatbot } from '../../services/chatbotControl'
import { ExternalLink, Filled, visibleTags } from '../common/Placeholder'

type ProjectDetailCardProps = {
    project: FeaturedProject
    showPlaceholders: boolean
}

/** A full project card for the Projects page. Its id makes /projects#<id> land on it. */
export function ProjectDetailCard({ project, showPlaceholders }: ProjectDetailCardProps) {
    const tags = visibleTags(project.tags, showPlaceholders)
    const showMetric = Boolean(project.metric) && (showPlaceholders || !isPlaceholder(project.metric))
    const showContext = Boolean(project.context) && (showPlaceholders || !isPlaceholder(project.context))

    return (
        <article id={project.id} className="home-card pj-card" aria-labelledby={`${project.id}-title`}>
            <h3 id={`${project.id}-title`} className="pj-title">
                {project.title}
            </h3>
            {showContext ? (
                <p className="pj-context">
                    <Filled value={project.context} showPlaceholders={showPlaceholders} />
                </p>
            ) : null}
            <p className="pj-outcome">
                <Filled value={project.outcome} showPlaceholders={showPlaceholders} />
                {showMetric ? (
                    <>
                        {' '}
                        <Filled value={project.metric} showPlaceholders={showPlaceholders} />
                    </>
                ) : null}
            </p>
            {project.details && project.details.length > 0 ? (
                <ul className="xp-bullets">
                    {project.details.map((detail) => (
                        <li key={detail}>{detail}</li>
                    ))}
                </ul>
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
                <ExternalLink href={project.codeUrl} label="View code" showPlaceholders={showPlaceholders} />
                <ExternalLink href={project.liveUrl} label="Live demo" showPlaceholders={showPlaceholders} />
                {project.opensChatbot ? (
                    <button type="button" className="home-project-link pj-link-button" onClick={() => openChatbot()}>
                        Try the assistant
                    </button>
                ) : null}
            </div>
        </article>
    )
}
