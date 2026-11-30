import { CHAT_INVITE } from '../../content/home'
import { openChatbot } from '../../services/chatbotControl'

/** One-line invitation that opens the existing chatbot window. */
export function ChatInvite() {
    return (
        <button type="button" className="home-chat-invite" onClick={() => openChatbot()}>
            <span aria-hidden="true">💬 </span>
            {CHAT_INVITE}
            <span aria-hidden="true"> →</span>
        </button>
    )
}
