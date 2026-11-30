import { useEffect } from 'react'

import { ClosingCta } from '../components/common/ClosingCta'
import { EarlierRoles, EducationList, ExperienceEntry, SkillGroups } from '../components/experience/ExperienceSections'
import { EARLIER_EXPERIENCE, EDUCATION, EXPERIENCE, HONORS, SKILL_GROUPS } from '../content/experience'
import { EXPERIENCE_PAGE } from '../content/pages'

/**
 * Experience first (recent roles, then a compact "Earlier roles" list), then
 * Skills, Education and Honors, ending with a call to action. Career facts
 * come from content/experience.ts; page text from content/pages.ts.
 */
export function ExperiencePage() {
    const { headings, cta } = EXPERIENCE_PAGE

    useEffect(() => {
        document.title = EXPERIENCE_PAGE.title
    }, [])

    return (
        <div className="experience-page">
            <section id="experience" className="xp-section" aria-labelledby="experience-heading">
                <h2 id="experience-heading" className="xp-section-heading">
                    {headings.experience}
                </h2>
                {EXPERIENCE.map((item) => (
                    <ExperienceEntry key={`${item.company}-${item.role}`} item={item} />
                ))}
                <EarlierRoles heading={headings.earlierRoles} items={EARLIER_EXPERIENCE} />
            </section>

            {SKILL_GROUPS.length > 0 ? (
                <section id="skills" className="xp-section" aria-labelledby="skills-heading">
                    <h2 id="skills-heading" className="xp-section-heading">
                        {headings.skills}
                    </h2>
                    <SkillGroups groups={SKILL_GROUPS} />
                </section>
            ) : null}

            <section id="education" className="xp-section" aria-labelledby="education-heading">
                <h2 id="education-heading" className="xp-section-heading">
                    {headings.education}
                </h2>
                <EducationList items={EDUCATION} />
            </section>

            {HONORS.length > 0 ? (
                <section id="honors" className="xp-section" aria-labelledby="honors-heading">
                    <h2 id="honors-heading" className="xp-section-heading">
                        {headings.honors}
                    </h2>
                    <ul className="xp-bullets xp-honors">
                        {HONORS.map((honor) => (
                            <li key={honor}>{honor}</li>
                        ))}
                    </ul>
                </section>
            ) : null}

            <ClosingCta
                headingId="experience-cta-heading"
                heading={cta.heading}
                actions={[
                    { kind: 'external', label: cta.linkedin.label, href: cta.linkedin.href },
                    { kind: 'route', label: cta.contact.label, to: cta.contact.href },
                    { kind: 'route', label: cta.projects.label, to: cta.projects.href },
                ]}
            />
        </div>
    )
}
