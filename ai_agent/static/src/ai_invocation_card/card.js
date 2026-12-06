/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

/**
 * Inline card for a pending `aih.tool.invocation`. Mounted by the Discuss
 * thread view whenever a message body contains
 * `data-ai-invocation-id="<id>"`. Two buttons: Confirm (green) → server
 * `action_confirm`; Cancel (red) → server `action_reject`.
 */
export class AiInvocationCard extends Component {
    static template = "ai_agent.AiInvocationCard";
    static props = {
        invocationId: { type: Number, optional: false },
        // Optional richer preview data — currently unused (the template
        // falls back to args on the invocation record). Kept for future
        // server-side pre-rendered payloads without requiring a refetch.
        payload: { type: Object, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ busy: false, resolved: false });
    }

    async _call(name) {
        if (this.state.busy || this.state.resolved) return;
        this.state.busy = true;
        try {
            await this.orm.call("aih.tool.invocation", name,
                                [[this.props.invocationId]]);
            this.state.resolved = true;
        } catch (e) {
            this.state.busy = false;
            throw e;
        }
    }

    onConfirm() { return this._call("action_confirm"); }
    onCancel()  { return this._call("action_reject"); }
}
