import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'

const RETRY_INTERVAL_MS = 50
const MAX_WAIT_MS = 2000

/** Find the element for a URL hash like "#projects" (null if there isn't one). */
export function findHashTarget(hash: string, root: Document = document): HTMLElement | null {
    const id = decodeURIComponent(hash.replace(/^#/, ''))
    return id ? root.getElementById(id) : null
}

/**
 * Makes links such as "/experience#projects" land on that section. React
 * Router doesn't do this itself, and the target may only appear after the
 * page content renders, so this retries briefly until it exists.
 * Renders nothing.
 */
export function ScrollToHash() {
    const { pathname, hash } = useLocation()

    useEffect(() => {
        if (!hash) {
            return undefined
        }

        let timerId: number | undefined
        const startedAt = Date.now()

        const tryScroll = () => {
            const target = findHashTarget(hash)
            if (target) {
                target.scrollIntoView({ behavior: 'smooth', block: 'start' })
                return
            }
            if (Date.now() - startedAt < MAX_WAIT_MS) {
                timerId = window.setTimeout(tryScroll, RETRY_INTERVAL_MS)
            }
        }

        tryScroll()
        return () => window.clearTimeout(timerId)
    }, [pathname, hash])

    return null
}
