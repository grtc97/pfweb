import { logWarning } from './logger'

/** The chatbot's own "Maximize chat" button (ChatbotWidget). */
const MAXIMIZE_BUTTON_SELECTOR = 'button[aria-label="Maximize chat"]'
const CHAT_INPUT_SELECTOR = '#chatbot-input'

/**
 * Open the chatbot from elsewhere on the page without changing the widget:
 * press its existing maximize button (works when minimized or closed, on
 * desktop and mobile), then move focus to the question box.
 *
 * Returns false (and logs a warning) if the chatbot isn't on the page.
 */
export function openChatbot(root: ParentNode = document): boolean {
    const maximizeButton = root.querySelector<HTMLButtonElement>(MAXIMIZE_BUTTON_SELECTOR)
    if (!maximizeButton) {
        logWarning('openChatbot: chatbot maximize button not found')
        return false
    }

    maximizeButton.click()
    // The input only exists once the panel has re-rendered open.
    window.setTimeout(() => {
        root.querySelector<HTMLTextAreaElement>(CHAT_INPUT_SELECTOR)?.focus()
    }, 0)
    return true
}
