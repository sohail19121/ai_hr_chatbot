/** @odoo-module **/
import {
  Component,
  xml,
  useState,
  onWillStart,
  useRef,
  onMounted,
  onPatched,
} from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

export class ChatbotWindow extends Component {
  static template = xml/* xml */ `
  <div class="container">
        <div class="chatbot-window" t-ref="chatbot-window">
            <style>
                /* All your existing styles remain here, unchanged */
                .chatbot-window {
                    position: fixed;
                    bottom: 110px; 
                    right: 20px;
                    width: 420px; 
                }
                .chatbot-header {
                    position: relative;
                    display: flex;
                    justify-content: space-between;
                    align-items: center;
                    cursor: move;
                }
                .chatbot-header > span {
                    white-space: nowrap;
                    overflow: hidden;
                    text-overflow: ellipsis;
                    flex-shrink: 1;
                }
                .user-list-btn {
                    background: none;
                    border: none;
                    font-size: 16px;
                    cursor: pointer;
                    color: #fff;
                    padding: 0 8px;
                    margin-left: auto;
                }
                .user-list-popover {
                    position: absolute;
                    top: 55px;
                    right: 10px;
                    width: 280px;
                    background: #fff;
                    border: 1px solid #ccc;
                    border-radius: 8px;
                    box-shadow: 0 4px 12px rgba(0,0,0,0.15);
                    z-index: 1051;
                    display: flex;
                    flex-direction: column;
                }
                .user-list-header {
                    display: flex;
                    justify-content: space-between;
                    align-items: center;
                    padding: 8px 12px;
                    border-bottom: 1px solid #eee;
                    background-color: #f9f9f9;
                }
                .user-list-header h5 {
                    margin: 0;
                    font-size: 14px;
                    font-weight: bold;
                    color: #444;
                    flex-grow: 1;
                }
                .user-search-bar-active {
                    flex-grow: 1;
                    display: flex;
                    align-items: center;
                    padding: 2px 6px;
                    background-color: #fff;
                    border-radius: 4px;
                    border: 1px solid #ddd;
                }
                .user-search-bar-active .fa-search {
                    color: #aaa;
                    margin-right: 8px;
                }
                .user-search-bar-active input {
                    border: none;
                    outline: none;
                    width: 100%;
                    font-size: 14px;
                }
                .header-actions {
                    display: flex;
                    align-items: center;
                }
                .header-icon-btn {
                    background: none;
                    border: none;
                    cursor: pointer;
                    font-size: 16px;
                    color: #666;
                    padding: 4px;
                    margin-left: 8px;
                    width: 28px;
                    height: 28px;
                    line-height: 28px;
                    text-align: center;
                }
                .header-icon-btn.close-popover-btn {
                    font-size: 22px;
                    font-weight: 300;
                }
                .user-list-popover .user-list {
                    list-style: none;
                    padding: 0;
                    margin: 0;
                    max-height: 250px;
                    overflow-y: auto;
                }
                .user-list-popover .user-list li {
                    padding: 10px 12px;
                    cursor: pointer;
                    border-bottom: 1px solid #f0f0f0;
                    font-size: 14px;
                }
                .user-list-popover .user-list li:last-child {
                    border-bottom: none;
                }
                .user-list-popover .user-list li:hover {
                    background-color: #f5f5f5;
                }
                .user-list-popover .user-list li.active {
                    background-color: #e0f0ff;
                    font-weight: bold;
                    color: #005a9e;
                }
            </style>

            <div class="chatbot-header" t-on-mousedown.prevent="startDrag">
                <span><t t-esc="currentChatUserName"/></span>
                <t t-if="state.viewableUsers.length > 1">
                    <button class="user-list-btn o_ripple" t-on-click="toggleUserList" title="Switch Conversation">
                        <i class="fa fa-users"/>
                    </button>
                </t>
                <button class="close-btn" t-on-click="props.close">×</button>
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
                                <!-- FINAL FIX: Use a placeholder span and manually set innerHTML in the onPatched hook. -->
                                <!-- This is the most reliable way to render raw HTML when t-out fails. -->
                                <span t-if="message.author === 'bot'" t-att-class="'bot-message-content'" t-att-data-message-key="message.localId || message.id" />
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
        </div>
    `;

  static props = {
    close: { type: Function },
  };

  setup() {
    this.orm = useService("orm");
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

    // Use a simple counter for local message keys to ensure uniqueness
    this.nextLocalId = 1;

    onWillStart(async () => {
      await this.loadChatHistory();
    });
    onMounted(() => {
      this.focusInput();
      this.renderBotMessages();
      this.scrollToBottom();
    });

    onPatched(() => {
      this.scrollToBottom();
      this.renderBotMessages();
      if (this.state.isSearchVisible && this.searchInputRef.el) {
        this.searchInputRef.el.focus();
      }
    });
  }

  renderBotMessages() {
    // This function manually renders HTML for bot messages after Owl has finished patching the DOM.
    const messageElements = this.messageListRef.el.querySelectorAll(
      ".bot-message-content"
    );
    messageElements.forEach((el) => {
      const key = el.dataset.messageKey;
      const message = this.state.messages.find(
        (m) => (m.localId || m.id) == key
      );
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
    return this.state.viewableUsers.filter((user) =>
      user.name.toLowerCase().includes(term)
    );
  }

  get currentChatUserName() {
    const user = this.state.viewableUsers.find(
      (u) => u.id === this.state.currentChatUserId
    );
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
      this.state.messages = [
        { author: "bot", is_thinking: true, localId: this.nextLocalId++ },
      ];
      await this.loadChatHistory(userId);
    }
  }

  async loadChatHistory(userId) {
    const kwargs = {};
    if (userId) {
      kwargs.target_user_id = userId;
    }
    const history = await this.orm.call(
      "ai.hr.chatbot",
      "get_chat_history",
      [],
      kwargs
    );
    this.state.sessionId = history.session_id;
    this.state.messages = history.messages;
    this.state.viewableUsers = history.viewable_users;
    this.state.currentChatUserId = history.current_chat_user_id;
    if (history.logged_in_user_id) {
      this.state.loggedInUserId = history.logged_in_user_id;
    }
  }

  focusInput() {
    this.inputRef.el?.focus();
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

    // Add a temporary localId for the key
    this.state.messages.push({
      localId: this.nextLocalId++,
      author: "user",
      content: question,
    });
    this.state.currentMessage = "";
    this.state.messages.push({
      localId: this.nextLocalId++,
      author: "bot",
      is_thinking: true,
    });

    const result = await this.orm.call(
      "ai.hr.chatbot",
      "get_chatbot_response",
      [question, this.state.sessionId]
    );

    this.state.messages.pop(); // Remove the "thinking" indicator

    // The new message from the server will have its own 'id' for the key
    this.state.messages.push({
      author: "bot",
      content: result.response,
      id: result.message_id || this.nextLocalId++,
    });
    this.state.sessionId = result.session_id;
  }

  startDrag(ev) {
    if (!this.chatbotWindowRef.el) {
      return;
    }
    const chatbot = this.chatbotWindowRef.el;

    const offsetX = ev.clientX - chatbot.getBoundingClientRect().left;
    const offsetY = ev.clientY - chatbot.getBoundingClientRect().top;

    const onMouseMove = (moveEvent) => {
      chatbot.style.left = `${moveEvent.clientX - offsetX}px`;
      chatbot.style.top = `${moveEvent.clientY - offsetY}px`;
    };

    const onMouseUp = () => {
      document.removeEventListener("mousemove", onMouseMove);
      document.removeEventListener("mouseup", onMouseUp);
    };

    document.addEventListener("mousemove", onMouseMove);
    document.addEventListener("mouseup", onMouseUp);
  }
}
