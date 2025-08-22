/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { WebClient } from "@web/webclient/webclient";
import { FabChatbot } from "../components/chatbot_fab/chatbot_fab";
import { onMounted, mount } from "@odoo/owl";

patch(WebClient.prototype, {
    setup() {
        super.setup(...arguments);

        onMounted(() => {
            const fabRoot = document.createElement('div');
            document.body.append(fabRoot);
            mount(FabChatbot, fabRoot, { env: this.env });
        });
    }
});