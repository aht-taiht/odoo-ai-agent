/** @odoo-module **/

import { registry } from "@web/core/registry";

/**
 * Client action: opens an `aih_chat` Discuss channel returned by
 * `aih.agent.action_open_chat()`.
 *
 * Python returns:
 *   { type: "ir.actions.client",
 *     tag:  "aih_agent.open_chat",
 *     params: { channel_id: <int> } }
 *
 * Phase 1: thin wrapper that forwards to `mail.action_discuss` with the
 * channel thread id as `active_id` (Odoo 17's Discuss client action resolves
 * `active_id` in the format `discuss.channel_<id>`, as 19 does). Phase 2 can layer in toasts,
 * systray notifications, or a "thinking…" indicator before forwarding.
 */
function openAiChat(env, action) {
    const channelId = action.params && action.params.channel_id;
    const threadId = `discuss.channel_${channelId}`;
    return env.services.action.doAction("mail.action_discuss", {
        additionalContext: { active_id: threadId, active_ids: [threadId] },
    });
}

registry.category("actions").add("aih_agent.open_chat", openAiChat);
