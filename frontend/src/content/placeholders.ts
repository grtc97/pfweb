/**
 * Placeholders are plain strings starting with "TODO" in the content files.
 *
 * In development they are shown (highlighted) so it's obvious what still needs
 * filling in. In a production build they are hidden, so an unfinished field
 * never shows "TODO" to visitors: a placeholder metric or link is simply left
 * out, and a project whose description is still a placeholder isn't listed.
 */

export const TODO_PREFIX = 'TODO'

/** True when a content value hasn't been filled in yet. */
export function isPlaceholder(value: string | undefined | null): boolean {
    return !value || value.trim().toUpperCase().startsWith(TODO_PREFIX)
}

/** Whether placeholders should be rendered (development builds only). */
export function shouldShowPlaceholders(isDev: boolean = import.meta.env.DEV): boolean {
    return isDev
}
