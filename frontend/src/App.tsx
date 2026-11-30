import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'

import { ChatbotWidget } from './components/ChatbotWidget'
import { ScrollToHash } from './components/ScrollToHash'
import { ContactPage } from './pages/ContactPage'
import { ExperiencePage } from './pages/ExperiencePage'
import { HomePage } from './pages/HomePage'
import { ProjectsPage } from './pages/ProjectsPage'
import { PROFILE } from './content/profile'

export const NAV_LINKS = [
    { to: '/', label: 'Home', end: true },
    { to: '/experience', label: 'Experience', end: false },
    { to: '/projects', label: 'Projects', end: false },
    { to: '/contact', label: 'Contact', end: false },
]

/**
 * Layout shared by every page: nav, page header (except on Home, which has
 * its own hero), the current page, footer and the chatbot sidebar. All
 * content is built in (src/content/*), so pages render with no loading step.
 */
export default function App() {
    // Home has its own hero (with the page's only h1), so the shared
    // name/title/location header is shown on the other pages only.
    const isHome = useLocation().pathname === '/'

    return (
        <div className="app-layout">
            <ScrollToHash />
            <nav className="site-nav-bar" aria-label="Main">
                <div className="site-nav">
                    {NAV_LINKS.map((link) => (
                        <NavLink
                            key={link.to}
                            to={link.to}
                            end={link.end}
                            className={({ isActive }) => `site-nav-link${isActive ? ' site-nav-link-active' : ''}`}
                        >
                            {link.label}
                        </NavLink>
                    ))}
                </div>
            </nav>

            <main className="main-content">
                {isHome ? null : (
                    <header className="page-header">
                        <div className="header-content">
                            <h1>{PROFILE.name}</h1>
                            <p className="headline">{PROFILE.title}</p>
                            <p className="location">{PROFILE.location}</p>
                        </div>
                    </header>
                )}

                <div className="page-content">
                    <Routes>
                        <Route path="/" element={<HomePage />} />
                        <Route path="/experience" element={<ExperiencePage />} />
                        <Route path="/projects" element={<ProjectsPage />} />
                        {/* The Blog page was removed for now; old /blog links go to Home. */}
                        <Route path="/blog" element={<Navigate to="/" replace />} />
                        <Route path="/contact" element={<ContactPage />} />
                    </Routes>
                </div>

                <footer className="site-footer">
                    {/* The year can differ between build time and viewing time. */}
                    <p suppressHydrationWarning>
                        &copy; {new Date().getFullYear()} {PROFILE.name}
                    </p>
                </footer>
            </main>

            <aside className="sidebar">
                <ChatbotWidget />
            </aside>
        </div>
    )
}
