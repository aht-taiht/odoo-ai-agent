/** @odoo-module **/

import { App, useEffect } from "@odoo/owl";
import { templates } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { Message } from "@mail/core/common/message";

import { AiInvocationCard } from "@aih_agent/ai_invocation_card/card";

/**
 * Patch the Discuss Message component to mount an `AiInvocationCard` into
 * every placeholder the server injects when an agent turn produces pending
 * tool invocations.
 *
 * Server contract (see `addons/aih_agent/utils/chat_engine.py`):
 *   <div data-oe-model="aih.tool.invocation" data-oe-id="<id>"></div>
 *
 * `data-oe-*` is in the html_sanitize safe_attrs whitelist (see
 * odoo/odoo/tools/mail.py), so the attrs survive server-side sanitization
 * and reach the client DOM. We mount the card component into each
 * placeholder, then destroy the Apps on cleanup so OWL doesn't leak.
 *
 * Odoo 17: the message HTML is `message.body` (19: `richBody`), the edit flag
 * is `state.isEditing` (19: `isEditing`), and a sub-App gets the compiled
 * `templates` document from `@web/core/assets` (19: `getTemplate`), like
 * `mountComponent` in `@web/env`.
 */
patch(Message.prototype, {
    setup() {
        super.setup(...arguments);
        this._aiCardApps = [];
        // Re-mount on body change, edit toggle, or message switch.
        useEffect(
            () => this._aiMountInvocationCards(),
            () => [this.message?.body, this.state.isEditing, this.message?.id]
        );
    },

    _aiMountInvocationCards() {
        // Cleanup previous mounts (always — even when body is null).
        for (const app of this._aiCardApps) {
            try {
                app.destroy();
            } catch {
                // App may already be torn down by OWL when the message is
                // removed; swallow.
            }
        }
        this._aiCardApps = [];
        const host = this.messageBody?.el;
        if (!host || this.state.isEditing) {
            return;
        }
        const placeholders = host.querySelectorAll(
            '[data-oe-model="aih.tool.invocation"][data-oe-id]'
        );
        for (const ph of placeholders) {
            const id = parseInt(ph.getAttribute("data-oe-id"), 10);
            if (!Number.isFinite(id) || id <= 0) {
                continue;
            }
            const app = new App(AiInvocationCard, {
                env: this.env,
                props: { invocationId: id },
                templates,
                dev: this.env.debug,
                translatableAttributes: ["data-tooltip"],
                translateFn: _t,
            });
            // The server puts fallback text in the placeholder for mail
            // clients and empty-body detection; the card replaces it.
            ph.replaceChildren();
            app.mount(ph);
            this._aiCardApps.push(app);
        }
    },
});
