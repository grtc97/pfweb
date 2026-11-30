import type { EducationItem, ExperienceItem, SkillGroup } from '../../types/portfolio'

/** "Company · Location", skipping whichever part is missing. */
export function companyLine(item: ExperienceItem): string {
    return [item.company, item.location].filter(Boolean).join(' · ')
}

/** One full role: title, company · location, years and bullets. */
export function ExperienceEntry({ item }: { item: ExperienceItem }) {
    return (
        <article className="xp-entry">
            <div className="xp-entry-head">
                <h3 className="xp-role">{item.role}</h3>
                {item.duration ? <span className="xp-years">{item.duration}</span> : null}
            </div>
            <p className="xp-company">{companyLine(item)}</p>
            {item.highlights.length > 0 ? (
                <ul className="xp-bullets">
                    {item.highlights.map((highlight) => (
                        <li key={highlight}>{highlight}</li>
                    ))}
                </ul>
            ) : null}
        </article>
    )
}

/** Older roles in a compact list: "Role · Company", years and one line each. */
export function EarlierRoles({ heading, items }: { heading: string; items: ExperienceItem[] }) {
    if (items.length === 0) {
        return null
    }

    return (
        <div className="xp-earlier">
            <h3 className="xp-earlier-heading">{heading}</h3>
            <div className="xp-entry xp-entry-compact">
                {items.map((item) => (
                    <div key={`${item.company}-${item.role}`} className="xp-earlier-item">
                        <div className="xp-entry-head">
                            <h4 className="xp-role xp-role-compact">
                                {item.role} · {item.company}
                            </h4>
                            {item.duration ? <span className="xp-years">{item.duration}</span> : null}
                        </div>
                        {item.highlights.length > 0 ? <p className="xp-company">{item.highlights.join(' ')}</p> : null}
                    </div>
                ))}
            </div>
        </div>
    )
}

/** Skills as labelled rows of tags. */
export function SkillGroups({ groups }: { groups: SkillGroup[] }) {
    return (
        <div className="xp-skill-groups">
            {groups.map((group) => (
                <div key={group.name || 'skills'} className="xp-skill-group">
                    {group.name ? <h3 className="xp-skill-group-name">{group.name}</h3> : null}
                    <ul className="home-tags" aria-label={group.name || 'Skills'}>
                        {group.skills.map((skill) => (
                            <li key={skill} className="home-tag">
                                {skill}
                            </li>
                        ))}
                    </ul>
                </div>
            ))}
        </div>
    )
}

/** Degrees: degree as the title, institution underneath, years on the right. */
export function EducationList({ items }: { items: EducationItem[] }) {
    return (
        <div className="xp-entry xp-entry-compact">
            {items.map((item) => (
                <div key={item.institution} className="xp-earlier-item">
                    <div className="xp-entry-head">
                        <h3 className="xp-role xp-role-compact">{item.degree || item.institution}</h3>
                        {item.years ? <span className="xp-years">{item.years}</span> : null}
                    </div>
                    {item.degree ? <p className="xp-company">{item.institution}</p> : null}
                </div>
            ))}
        </div>
    )
}
