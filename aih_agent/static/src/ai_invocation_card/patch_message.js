/** @odoo-module **/

import { status } from "@odoo/owl";
import { mountComponent } from "@html_editor/others/embedded_component_utils";
import { patch } from "@web/core/utils/patch";
import { Message } from "@mail/core/common/message";

import { AiInvocationCard } from "@aih_agent/ai_invocation_card/card";

const PLACEHOLDER = '[data-oe-model="aih.tool.invocation"][data-oe-id]';

/**
 * Patch the Discuss Message component to mount an `AiInvocationCard` into
 * every placeholder the server injects when an agent turn produces pending
 * tool invocations.
 *
 * Server contract (see `aih_agent/utils/chat_engine.py`):
 *   <div data-oe-model="aih.tool.invocation" data-oe-id="<id>"></div>
 *
 * `data-oe-*` is in the html_sanitize safe_attrs whitelist (see
 * odoo/tools/mail.py), so the attrs survive server-side sanitization and
 * reach the client DOM.
 *
 * Odoo 20: Message prepares its rendered body in `prepareMessageBody(bodyEl)`
 * and destroys the component roots it returns when the body changes, when the
 * message goes into edit mode (no body is prepared then) or when it unmounts.
 * The cards are mounted there with 20's own helper (the one Message uses for
 * embedded code blocks), so they follow the same lifecycle.
 */
patch(Message.prototype, {
    prepareMessageBody(bodyEl) {
        const roots = super.prepareMessageBody(...arguments) ?? [];
        if (!bodyEl) {
            return roots;
        }
        return [...roots, ...this._aiMountInvocationCards(bodyEl)];
    },

    _aiMountInvocationCards(bodyEl) {
        const roots = [];
        for (const placeholder of bodyEl.querySelectorAll(PLACEHOLDER)) {
            const id = parseInt(placeholder.getAttribute("data-oe-id"), 10);
            if (!Number.isFinite(id) || id <= 0) {
                continue;
            }
            // The server puts fallback text in the placeholder for mail
            // clients and empty-body detection; the card replaces it.
            placeholder.replaceChildren();
            const { root, mountPromise } = mountComponent(
                this.app,
                AiInvocationCard,
                placeholder,
                { invocationId: id },
                this.env,
                {
                    // The body may have been re-rendered while the card loaded.
                    onBeforeComplete: () =>
                        status(this) !== "destroyed" && placeholder.isConnected
                            ? undefined
                            : false,
                }
            );
            // A detached placeholder makes the mount fail; that is expected.
            mountPromise.catch(() => {});
            roots.push(root);
        }
        return roots;
    },
});
