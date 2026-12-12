/** @odoo-module **/

import { registry } from "@web/core/registry";

// An AI chat whose last agent reply is only a confirmation card: the card is
// mounted (not "This message has been removed") and the token gauge shows.
registry.category("web_tour.tours").add("aih_agent_card_and_gauge", {
    test: true,
    steps: () => [
        {
            trigger: ".o-mail-Message .o_ai_invocation_card",
            run() {
                if (document.body.innerText.includes("This message has been removed")) {
                    throw new Error("a card-only reply is shown as removed");
                }
                const ph = document.querySelector('[data-oe-model="aih.tool.invocation"]');
                const text = [...ph.childNodes].filter((n) => n.nodeType === Node.TEXT_NODE);
                if (text.some((n) => n.textContent.trim())) {
                    throw new Error("the fallback text is still shown next to the card");
                }
            },
        },
        {
            // Above the composer, as a sibling: inside it would join its grid.
            trigger: ".o_ai_token_gauge:contains(tokens) + .o-mail-Composer",
            run() {
                const text = document.querySelector(".o_ai_token_gauge").innerText;
                // Context size = the last call's total (10), not a running sum.
                if (!text.startsWith("10 /")) {
                    throw new Error(`the gauge does not show the context size: ${text}`);
                }
            },
        },
    ],
});
