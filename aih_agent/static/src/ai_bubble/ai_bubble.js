/** @odoo-module **/

import { Component, useState, useRef, onMounted, onWillUnmount } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { browser } from "@web/core/browser/browser";

const POS_KEY = "aih_agent.bubble.pos";
const EDGE_GAP = 8; // px from the screen edge when snapped
const DRAG_THRESHOLD = 5; // px the pointer must move before it counts as a drag

function clamp(v, lo, hi) {
    return Math.min(Math.max(v, lo), hi);
}

/**
 * Floating AI launcher bubble.
 *
 * Click → shows agent picker dropdown.
 * Drag  → reposition; on release the bubble snaps to the nearest vertical edge
 *         (left/right) keeping the drop height. Position persists in localStorage.
 * Default position: vertically centred against the right edge.
 *
 * Select agent → get/create aih_chat channel via Python, then open the native
 * Discuss ChatWindow. Odoo 17 has no `store.Thread.getOrFetch` / `thread.open()`:
 * the `mail.thread` service fetches the channel (`fetchChannel`, like the Discuss
 * client action does) and opens it (`open`: a chat window, or the Discuss panel
 * when Discuss is the current app).
 */
export class AiBubble extends Component {
    static template = "aih_agent.AiBubble";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.mailStore = useService("mail.store");
        this.threadService = useService("mail.thread");
        this.rootRef = useRef("root");

        this.state = useState({
            open: false,
            agents: [],
            loading: false,
            // Position
            side: "right", // "left" | "right" — snapped edge
            top: null, // px from top, null => vertically centred
            dragging: false,
            dragX: 0, // free position while dragging
            dragY: 0,
        });

        this._loadPos();

        // Non-reactive drag bookkeeping.
        this._drag = { active: false, moved: false, startX: 0, startY: 0, offX: 0, offY: 0 };

        this._onPointerMove = this._onPointerMove.bind(this);
        this._onPointerUp = this._onPointerUp.bind(this);
        this._onResize = this._onResize.bind(this);

        this._onDocMousedown = (ev) => {
            const el = this.rootRef.el;
            if (el && !el.contains(ev.target)) {
                this.state.open = false;
            }
        };

        onMounted(() => {
            document.addEventListener("mousedown", this._onDocMousedown);
            browser.addEventListener("resize", this._onResize);
        });
        onWillUnmount(() => {
            document.removeEventListener("mousedown", this._onDocMousedown);
            browser.removeEventListener("resize", this._onResize);
            document.removeEventListener("pointermove", this._onPointerMove);
            document.removeEventListener("pointerup", this._onPointerUp);
        });
    }

    // ── Position persistence ────────────────────────────────────────────────

    _loadPos() {
        try {
            const raw = browser.localStorage.getItem(POS_KEY);
            if (raw) {
                const p = JSON.parse(raw);
                if (p.side === "left" || p.side === "right") {
                    this.state.side = p.side;
                }
                this.state.top = typeof p.top === "number" ? p.top : null;
            }
        } catch {
            // Corrupt value — fall back to defaults.
        }
    }

    _savePos() {
        try {
            browser.localStorage.setItem(
                POS_KEY,
                JSON.stringify({ side: this.state.side, top: this.state.top })
            );
        } catch {
            // Storage unavailable (private mode) — position just won't persist.
        }
    }

    /** Inline style driving the root's fixed position. */
    get rootStyle() {
        if (this.state.dragging) {
            return `left:${this.state.dragX}px;top:${this.state.dragY}px;right:auto;bottom:auto;transform:none`;
        }
        const horiz =
            this.state.side === "left"
                ? `left:${EDGE_GAP}px;right:auto`
                : `right:${EDGE_GAP}px;left:auto`;
        const vert =
            this.state.top === null
                ? "top:50%;bottom:auto;transform:translateY(-50%)"
                : `top:${this.state.top}px;bottom:auto;transform:none`;
        return `${horiz};${vert}`;
    }

    _onResize() {
        if (this.state.top === null) {
            return;
        }
        const size = this.rootRef.el?.offsetWidth || 56;
        this.state.top = clamp(this.state.top, EDGE_GAP, window.innerHeight - size - EDGE_GAP);
    }

    // ── Drag handling ───────────────────────────────────────────────────────

    onPointerDown(ev) {
        if (ev.button !== 0) {
            return; // left button / primary touch only
        }
        ev.preventDefault(); // suppress native image drag-ghost
        const rect = this.rootRef.el.getBoundingClientRect();
        this._drag = {
            active: true,
            moved: false,
            startX: ev.clientX,
            startY: ev.clientY,
            offX: ev.clientX - rect.left,
            offY: ev.clientY - rect.top,
        };
        this.state.dragX = rect.left;
        this.state.dragY = rect.top;
        document.addEventListener("pointermove", this._onPointerMove);
        document.addEventListener("pointerup", this._onPointerUp);
    }

    _onPointerMove(ev) {
        if (!this._drag.active) {
            return;
        }
        const dx = ev.clientX - this._drag.startX;
        const dy = ev.clientY - this._drag.startY;
        if (!this._drag.moved && Math.hypot(dx, dy) < DRAG_THRESHOLD) {
            return;
        }
        this._drag.moved = true;
        this.state.open = false;
        this.state.dragging = true;
        const size = this.rootRef.el?.offsetWidth || 56;
        this.state.dragX = clamp(ev.clientX - this._drag.offX, 0, window.innerWidth - size);
        this.state.dragY = clamp(ev.clientY - this._drag.offY, 0, window.innerHeight - size);
    }

    _onPointerUp() {
        if (!this._drag.active) {
            return;
        }
        this._drag.active = false;
        document.removeEventListener("pointermove", this._onPointerMove);
        document.removeEventListener("pointerup", this._onPointerUp);

        if (!this._drag.moved) {
            // No real movement → treat as a click.
            this.onBubbleClick();
            return;
        }
        // Snap horizontally to the nearest edge, keep the drop height.
        const size = this.rootRef.el?.offsetWidth || 56;
        const centerX = this.state.dragX + size / 2;
        this.state.side = centerX < window.innerWidth / 2 ? "left" : "right";
        this.state.top = clamp(this.state.dragY, EDGE_GAP, window.innerHeight - size - EDGE_GAP);
        this.state.dragging = false;
        this._savePos();
    }

    // ── Picker / chat ───────────────────────────────────────────────────────

    async onBubbleClick() {
        if (this.state.open) {
            this.state.open = false;
            return;
        }
        this.state.open = true;
        this.state.loading = true;
        try {
            this.state.agents = await this.orm.call("aih.agent", "get_active_agents", []);
        } catch {
            this.state.agents = [];
        } finally {
            this.state.loading = false;
        }
    }

    async selectAgent(agent) {
        this.state.open = false;
        // Get or create the aih_chat discuss.channel for this user + agent.
        const result = await this.orm.call("aih.agent", "action_open_chat", [[agent.id]]);
        const channelId = result.params.channel_id;
        // Open as a native Discuss ChatWindow — identical to the discuss chat UI.
        let thread = this.mailStore.Thread.get({ model: "discuss.channel", id: channelId });
        if (!thread?.type) {
            thread = await this.threadService.fetchChannel(channelId);
        }
        if (thread) {
            this.threadService.open(thread);
        }
    }

    close() {
        this.state.open = false;
    }
}

registry.category("main_components").add("aih_agent.AiBubble", {
    Component: AiBubble,
    props: {},
});
