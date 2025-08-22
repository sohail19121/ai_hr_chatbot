/** @odoo-module **/

// 1. Import useState, and your separate ChatbotWindow component
import { Component, xml, useState } from "@odoo/owl";
import { ChatbotWindow } from "./chatbot_window"; // Adjust path if needed

export class FabChatbot extends Component {
    static template = xml`
        <div>
            <!--
                CHANGE: The click handler now toggles the visibility.
                It sets isWindowVisible to the opposite of its current value.
            -->
            <button class="fab-chatbot o_ripple" t-on-click="() => this.state.isWindowVisible = !this.state.isWindowVisible" title="Open/Close HR Chatbot">
                <i class="fa fa-comments"/>
            </button>
            
            <!-- This part remains the same -->
            <ChatbotWindow t-if="state.isWindowVisible" close="() => this.state.isWindowVisible = false"/>
        </div>
    `;

    // 4. Add ChatbotWindow to the components list
    static components = { ChatbotWindow };
    
    // 5. Use useState to manage visibility
    setup() {
        this.state = useState({
            isWindowVisible: false,
        });
    }
}
