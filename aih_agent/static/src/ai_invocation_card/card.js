/** @odoo-module **/

import { Component, onWillStart, proxy, status, t, useProps } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

const STATES = {
    pending: { label: "Pending confirmation", badge: "text-bg-warning" },
    done: { label: "Done", badge: "text-bg-success" },
    rejected: { label: "Cancelled", badge: "text-bg-secondary" },
    error: { label: "Failed", badge: "text-bg-danger" },
};

/**
 * Confirm/Cancel calls still running, by invocation id.
 *
 * Odoo 20's Message re-prepares its body (destroying and re-mounting the cards in it) on
 * some re-renders, e.g. the one caused by clicking inside the message. The card that was
 * clicked is then gone before its call returns, and a component's service calls never
 * resolve once it is destroyed. The call is therefore kept here, outside the component, and
 * a card mounted while it runs waits for it before loading: it shows the outcome instead of
 * a stale "Pending" with live buttons.
 */
const inFlight = new Map();

/**
 * Inline card for an `aih.tool.invocation`, mounted by patch_message.js into the
 * `<div data-oe-model="aih.tool.invocation" data-oe-id="…">` placeholder of the
 * agent's message.
 *
 * The placeholder only carries the id, so the card loads its own payload
 * (`get_card_payload`) on mount: without it the user would confirm blind — no model,
 * no values. After Confirm/Cancel it reloads, so the badge shows the real outcome
 * (done / cancelled / failed + error) instead of staying "Pending".
 *
 * Odoo 20 / OWL 3: props declared with `useProps`, state in `proxy()`.
 */
export class AiInvocationCard extends Component {
    static template = "aih_agent.AiInvocationCard";
    props = useProps({
        invocationId: t.number(),
        payload: t.object().optional(),
    });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({ busy: false, payload: this.props.payload || null, loadError: false });
        onWillStart(() => this._load());
    }

    async _load() {
        await inFlight.get(this.props.invocationId)?.catch(() => {});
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
        const id = this.props.invocationId;
        // The unprotected service: the call must complete even if this card is re-mounted.
        const call = this.env.services.orm.call("aih.tool.invocation", name, [[id]]);
        inFlight.set(id, call);
        try {
            await call;
        } finally {
            if (inFlight.get(id) === call) {
                inFlight.delete(id);
            }
            // A card re-mounted meanwhile reloads itself; reloading this destroyed one would
            // never resolve and would swallow an error of the call (e.g. not the requester).
            if (status(this) !== "destroyed") {
                // Reload in both outcomes: a failed confirm is recorded as state=error.
                await this._load();
                this.state.busy = false;
            }
        }
    }

    onConfirm() {
        return this._call("action_confirm");
    }

    onCancel() {
        return this._call("action_reject");
    }
}
