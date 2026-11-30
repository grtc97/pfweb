import { WHAT_I_BRING } from '../../content/home'

/** Three capability cards. */
export function WhatIBring() {
    return (
        <section className="home-section" aria-labelledby="what-i-bring-heading">
            <h2 id="what-i-bring-heading" className="home-section-heading">
                What I bring
            </h2>
            <div className="home-card-grid">
                {WHAT_I_BRING.map((capability) => (
                    <article key={capability.title} className="home-card">
                        <h3 className="home-card-title">{capability.title}</h3>
                        <p className="home-card-text">{capability.description}</p>
                    </article>
                ))}
            </div>
        </section>
    )
}
