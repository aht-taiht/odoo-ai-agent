/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

const STATES = {
    pending: { label: "Pending confirmation", badge: "text-bg-warning" },
    done: { label: "Done", badge: "text-bg-success" },
    rejected: { label: "Cancelled", badge: "text-bg-secondary" },
    error: { label: "Failed", badge: "text-bg-danger" },
};

/**
 * Inline card for an `aih.tool.invocation`, mounted by patch_message.js into the
 * `<div data-oe-model="aih.tool.invocation" data-oe-id="…">` placeholder of the
 * agent's message.
 *
 * The placeholder only carries the id, so the card loads its own payload
 * (`get_card_payload`) on mount: without it the user would confirm blind — no model,
 * no values. After Confirm/Cancel it reloads, so the badge shows the real outcome
 * (done / cancelled / failed + error) instead of staying "Pending".
 */
export class AiInvocationCard extends Component {
    static template = "aih_agent.AiInvocationCard";
    static props = {
        invocationId: { type: Number, optional: false },
        payload: { type: Object, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ busy: false, payload: this.props.payload || null, loadError: false });
        onWillStart(() => this._load());
    }

    async _load() {
        try {
            this.state.payload = await this.orm.call(
                "aih.tool.invocation", "get_card_payload", [[this.props.invocationId]]);
            this.state.loadError = false;
        } catch {
            // No access / deleted: show a neutral card instead of breaking the message.
            this.state.loadError = true;
        }
    }

    // OWL template expressions resolve names on the component, so `JSON` is not
    // reachable from the template (TypeError: reading 'stringify' of undefined).
    json(value) {
        return JSON.stringify(value);
    }

    get payload() {
        return this.state.payload;
    }

    get preview() {
        return (this.payload && this.payload.preview) || {};
    }

    get status() {
        return STATES[this.payload && this.payload.state] || STATES.pending;
    }

    get isPending() {
        return !this.state.loadError && (!this.payload || this.payload.state === "pending");
    }

    async _call(name) {
        if (this.state.busy || !this.isPending) {
            return;
        }
        this.state.busy = true;
        try {
            await this.orm.call("aih.tool.invocation", name, [[this.props.invocationId]]);
        } finally {
            // Reload in both outcomes: a failed confirm is recorded as state=error.
            await this._load();
            this.state.busy = false;
        }
    }

    onConfirm() {
        return this._call("action_confirm");
    }

    onCancel() {
        return this._call("action_reject");
    }
}
