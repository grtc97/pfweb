import type { ReactNode } from 'react'
import { Link, useInRouterContext } from 'react-router-dom'

type SiteLinkProps = {
    /** On-site path such as "/projects#wakau" (already checked with isSitePath). */
    to: string
    className?: string
    title?: string
    'aria-label'?: string
    onClick?: () => void
    children: ReactNode
}

/**
 * A link to a page of this site. Inside the app it uses the router, so the
 * page changes behind the chat without a reload and the conversation stays.
 * Outside a router (e.g. a component rendered on its own) it is a plain link.
 */
export function SiteLink({ to, children, ...rest }: SiteLinkProps) {
    if (useInRouterContext()) {
        return (
            <Link to={to} {...rest}>
                {children}
            </Link>
        )
    }
    return (
        <a href={to} {...rest}>
            {children}
        </a>
    )
}
