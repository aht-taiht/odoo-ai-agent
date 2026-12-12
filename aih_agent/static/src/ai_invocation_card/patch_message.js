/** @odoo-module **/

import { App, useEffect } from "@odoo/owl";
import { getTemplate } from "@web/core/templates";
import { appTranslateFn } from "@web/core/l10n/translation";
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
 * Pattern reference for OWL sub-component mount in Odoo 19:
 *   odoo/addons/web/static/src/core/emoji_picker/emoji_picker.js:567-582
 */
patch(Message.prototype, {
    setup() {
        super.setup(...arguments);
        this._aiCardApps = [];
        // Re-mount on body change, edit toggle, or message switch.
        useEffect(
            () => this._aiMountInvocationCards(),
            () => [
                this.message?.richBody,
                this.isEditing,
                this.message?.id,
            ]
        );
    },

    _aiMountInvocationCards() {
        // Cleanup previous mounts (always — even when body is null).
        for (const app of this._aiCardApps) {
            try {
                app.destroy();
            } catch (_e) {
                // App may already be torn down by OWL when the message is
                // removed; swallow.
            }
        }
        this._aiCardApps = [];
        const host = this.messageBody?.el;
        if (!host || this.isEditing) {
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
                getTemplate,
                translatableAttributes: ["data-tooltip"],
                translateFn: appTranslateFn,
            });
            // The server puts fallback text in the placeholder for mail
            // clients and empty-body detection; the card replaces it.
            ph.replaceChildren();
            app.mount(ph);
            this._aiCardApps.push(app);
        }
    },
});
