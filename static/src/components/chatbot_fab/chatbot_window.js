/** @odoo-module **/

import { Component, xml, useState, onWillStart, useRef, onMounted, onPatched } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

export class ChatbotWindow extends Component {
    static template = xml/* xml */ `
        <div class="chatbot-window" t-ref="chatbot-window">
            <div class="chatbot-header" t-on-mousedown.prevent="startDrag">
                <span><t t-esc="currentChatUserName"/></span>
                <div class="header-button-cluster">
                    
                    <t t-if="state.viewableUsers.length > 1">
                        <button class="user-list-btn o_ripple" t-on-click="toggleUserList" title="Switch Conversation">
                            <i class="fa fa-users"/>
                        </button>
                    </t>
                        <button class="close-btn" t-on-click.stop="props.close">×</button>
                </div>
            </div>

            <t t-if="state.isUserListVisible">
                <div class="user-list-popover">
                    <div class="user-list-header">
                        <h5 t-if="!state.isSearchVisible">Switch Conversation</h5>
                        <div t-if="state.isSearchVisible" class="user-search-bar-active">
                            <i class="fa fa-search"/>
                            <input type="text" placeholder="Search..." t-model="state.searchTerm" t-ref="searchInput"/>
                        </div>
                        <div class="header-actions">
                            <button class="header-icon-btn" t-on-click="toggleSearch">
                                <i t-att-class="state.isSearchVisible ? 'fa fa-times' : 'fa fa-search'"/>
                            </button>
                            <button class="header-icon-btn close-popover-btn" t-on-click="toggleUserList">×</button>
                        </div>
                    </div>
                    <ul class="user-list">
                        <t t-foreach="filteredUsers" t-as="user" t-key="user.id">
                            <li t-att-class="user.id === state.currentChatUserId ? 'active' : ''"
                                t-on-click="() => this.selectUser(user.id)">
                                <t t-esc="user.name"/>
                            </li>
                        </t>
                    </ul>
                </div>
            </t>
            
            <div class="chatbot-messages" t-ref="message-list">
                <t t-foreach="state.messages" t-as="message" t-key="message.localId || message.id">
                    <t t-if="message.type === 'date_separator'">
                        <div class="date-separator">
                            <span><t t-esc="message.content"/></span>
                        </div>
                    </t>
                    <t t-else="">
                        <div t-attf-class="chat-bubble {{ message.author }}">
                            <t t-if="message.is_thinking">
                                <div class="thinking-indicator">
                                    <span></span><span></span><span></span>
                                </div>
                            </t>
                            <t t-else="">
                                <span t-if="message.author === 'bot'" class="bot-message-content" t-att-data-message-key="message.localId || message.id" />
                                <span t-if="message.author === 'user'" t-esc="message.content"/>
                            </t>
                        </div>
                    </t>
                </t>
            </div>
            
            <t t-if="state.currentChatUserId === state.loggedInUserId">
                <div class="chatbot-footer">
                    <form class="chatbot-input-form" t-on-submit.prevent="sendMessage">
                        <input 
                            type="text" 
                            class="chatbot-input o_input" 
                            placeholder="Type your message..." 
                            t-model="state.currentMessage"
                            autocomplete="off"
                            t-ref="input"
                        />
                        <button type="submit" class="send-btn o_ripple" aria-label="Send">
                            <i class="fa fa-paper-plane"/>
                        </button>
                    </form>
                </div>
            </t>
        </div>
    `;

    static props = {
        close: { type: Function },
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.messageListRef = useRef("message-list");
        this.inputRef = useRef("input");
        this.searchInputRef = useRef("searchInput");
        this.chatbotWindowRef = useRef("chatbot-window");

        this.state = useState({
            messages: [],
            currentMessage: "",
            sessionId: null,
            viewableUsers: [],
            currentChatUserId: null,
            isUserListVisible: false,
            loggedInUserId: null,
            searchTerm: "",
            isSearchVisible: false,
        });

        this.nextLocalId = 1;

        onWillStart(async () => {
            await this.loadChatHistory();
        });

        onMounted(() => {
            this.focusInput();
            this.renderBotMessages();
            this.scrollToBottom();
                // --- NEW: LOGIC TO CLOSE ON OUTSIDE CLICK ---
            const handleClickOutside = (event) => {
                    // Find the main floating button by its class name
                    const fabButton = document.querySelector('.fab-chatbot');

                    // If the click was on the floating button, do nothing and let it toggle itself.
                    if (fabButton && fabButton.contains(event.target)) {
                        return;
                    }

                    // If the click was anywhere else outside the window, close it.
                    if (this.chatbotWindowRef.el && !this.chatbotWindowRef.el.contains(event.target)) {
                        this.props.close();
                    }
                };

                document.addEventListener("mousedown", handleClickOutside);

                // Return a cleanup function to remove the listener
                return () => {
                    document.removeEventListener("mousedown", handleClickOutside);
                };
        });
        
        onPatched(() => {
            this.scrollToBottom();
            this.renderBotMessages();
            if (this.state.isSearchVisible && this.searchInputRef.el) {
                this.searchInputRef.el.focus();
            }
        });
    }

    // NEW HELPER METHOD
    /**
     * Formats a date for the separator.
     * @param {Date} date The date to format.
     * @returns {string} "Today", "Yesterday", or a full date string.
     */
    formatDateSeparator(date) {
        const today = new Date();
        today.setHours(0, 0, 0, 0);

        const yesterday = new Date(today);
        yesterday.setDate(today.getDate() - 1);

        const messageDate = new Date(date);
        messageDate.setHours(0, 0, 0, 0);

        if (today.getTime() === messageDate.getTime()) {
            return "Today";
        }
        if (yesterday.getTime() === messageDate.getTime()) {
            return "Yesterday";
        }
        return messageDate.toLocaleDateString(undefined, {
            year: 'numeric',
            month: 'long',
            day: 'numeric',
        });
    }

    // NEW HELPER METHOD
    /**
     * Injects date separators into a list of messages.
     * Assumes messages are sorted chronologically and have a `create_date` property.
     * @param {Array} messages The sorted list of message objects.
     * @returns {Array} A new list of messages including date separators.
     */
    addDateSeparators(messages) {
        if (!messages || messages.length === 0) {
            return [];
        }

        const messagesWithSeparators = [];
        let lastDate = null;

        messages.forEach(message => {
            // Assuming the message object has a `create_date` field from Odoo.
            if (!message.create_date) {
                messagesWithSeparators.push(message);
                return;
            }

            const messageDate = new Date(message.create_date.replace(" ", "T") + "Z"); // Handle timezone
            const messageDay = messageDate.toDateString();

            if (messageDay !== lastDate) {
                messagesWithSeparators.push({
                    type: 'date_separator',
                    content: this.formatDateSeparator(messageDate),
                    localId: 'sep_' + messageDay, // Unique key for the separator
                });
                lastDate = messageDay;
            }
            messagesWithSeparators.push(message);
        });

        return messagesWithSeparators;
    }

    renderBotMessages() {
        const messageElements = this.messageListRef.el.querySelectorAll('.bot-message-content');
        messageElements.forEach(el => {
            const key = el.dataset.messageKey;
            const message = this.state.messages.find(m => (m.localId || m.id) == key);
            if (message && message.content && el.innerHTML !== message.content) {
                el.innerHTML = message.content;
            }
        });
    }
    
    get filteredUsers() {
        const term = this.state.searchTerm.toLowerCase();
        if (!term) {
            return this.state.viewableUsers;
        }
        return this.state.viewableUsers.filter(user => 
            user.name.toLowerCase().includes(term)
        );
    }

    get currentChatUserName() {
        const user = this.state.viewableUsers.find(u => u.id === this.state.currentChatUserId);
        return user ? user.name : "AI Assistant";
    }

    toggleUserList() {
        this.state.isUserListVisible = !this.state.isUserListVisible;
        if (!this.state.isUserListVisible) {
            this.state.isSearchVisible = false;
            this.state.searchTerm = "";
        }
    }
    
    toggleSearch() {
        this.state.isSearchVisible = !this.state.isSearchVisible;
        if (!this.state.isSearchVisible) {
            this.state.searchTerm = "";
        }
    }

    async selectUser(userId) {
        if (userId !== this.state.currentChatUserId) {
            this.toggleUserList();
            this.state.messages = [{ author: 'bot', is_thinking: true, localId: this.nextLocalId++ }];
            await this.loadChatHistory(userId);
        }
    }

    async loadChatHistory(userId) {
        const kwargs = {};
        if (userId) {
            kwargs.target_user_id = userId;
        }
        const history = await this.orm.call("ai.hr.chatbot", "get_chat_history", [], kwargs);
        this.state.sessionId = history.session_id;
        
        // MODIFIED: Process messages to add separators
        this.state.messages = this.addDateSeparators(history.messages);
        
        this.state.viewableUsers = history.viewable_users;
        this.state.currentChatUserId = history.current_chat_user_id;
        if (history.logged_in_user_id) {
            this.state.loggedInUserId = history.logged_in_user_id;
        }
    }

    focusInput() {
        if (this.inputRef.el) {
            this.inputRef.el.focus();
        }
    }

    scrollToBottom() {
        const el = this.messageListRef.el;
        if (el) {
            el.scrollTop = el.scrollHeight;
        }
    }

    async sendMessage() {
        const question = this.state.currentMessage.trim();
        if (!question) return;

        // MODIFIED: Add a "Today" separator if it doesn't exist
        const hasTodaySeparator = this.state.messages.some(
            msg => msg.type === 'date_separator' && msg.content === 'Today'
        );
        if (!hasTodaySeparator) {
            this.state.messages.push({
                type: 'date_separator',
                content: 'Today',
                localId: 'sep_today_' + Date.now(),
            });
        }
        
        this.state.messages.push({ localId: this.nextLocalId++, author: 'user', content: question });
        this.state.currentMessage = "";
        this.state.messages.push({ localId: this.nextLocalId++, author: 'bot', is_thinking: true });
        
        const result = await this.orm.call(
            "ai.hr.chatbot",
            "get_chatbot_response",
            [question, this.state.sessionId]
        );
        
        // Find and remove the "thinking" indicator by its localId
        const thinkingIndex = this.state.messages.findIndex(m => m.is_thinking);
        if (thinkingIndex > -1) {
            this.state.messages.splice(thinkingIndex, 1);
        }
        
        // Add the real bot response. The next `loadChatHistory` will fix its date position.
        this.state.messages.push({ author: 'bot', content: result.response, id: result.message_id || this.nextLocalId++, create_date: result.create_date });
        this.state.sessionId = result.session_id;
    }

    startDrag(ev) {
        if (!this.chatbotWindowRef.el) return;
        
        const chatbot = this.chatbotWindowRef.el;
        const offsetX = ev.clientX - chatbot.getBoundingClientRect().left;
        const offsetY = ev.clientY - chatbot.getBoundingClientRect().top;

        const onMouseMove = (moveEvent) => {
            chatbot.style.left = `${moveEvent.clientX - offsetX}px`;
            chatbot.style.top = `${moveEvent.clientY - offsetY}px`;
            chatbot.style.bottom = 'auto';
            chatbot.style.right = 'auto';
        };

        const onMouseUp = () => {
            document.removeEventListener("mousemove", onMouseMove);
            document.removeEventListener("mouseup", onMouseUp);
        };

        document.addEventListener("mousemove", onMouseMove);
        document.addEventListener("mouseup", onMouseUp);
    }
}