/** @odoo-module **/

import { Component, useState, onMounted, onWillUnmount } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

/**
 * Token gauge for an `aih_chat` Discuss channel. Mounted by the channel
 * header; reads `used`/`max` from `discuss.channel.get_token_stats` and
 * listens to `aih_agent/token_update` bus events to update in real time.
 *
 * Odoo 17: bus_service is read from env.services (useService refuses it, its
 * `async: true` metadata is not a method list) and has no unsubscribe, so the
 * gauge listens to the raw "notification" event and removes that listener.
 */
export class AiTokenGauge extends Component {
    static template = "aih_agent.AiTokenGauge";
    static props = {
        channelId: { type: Number, optional: false },
    };

    setup() {
        this.orm = useService("orm");
        this.busService = this.env.services.bus_service;
        this.state = useState({ used: 0, max: 0, ratio: 0 });
        this._onUpdate = this._onUpdate.bind(this);
        this._onNotification = this._onNotification.bind(this);
        onMounted(() => {
            this._refresh();
            this.busService.addEventListener("notification", this._onNotification);
        });
        onWillUnmount(() => {
            this.busService.removeEventListener("notification", this._onNotification);
        });
    }

    get _color() {
        const r = this.state.ratio;
        if (r < 0.6) return "bg-success";
        if (r < 0.8) return "bg-warning";
        return "bg-danger";
    }

    get _text() {
        if (!this.state.max) return "— / —";
        return `${this.state.used.toLocaleString()} / ` +
               `${this.state.max.toLocaleString()} tokens ` +
               `(${Math.round(this.state.ratio * 100)}%)`;
    }

    async _refresh() {
        const stats = await this.orm.call(
            "discuss.channel", "get_token_stats", [[this.props.channelId]]);
        this.state.used = stats.used;
        this.state.max = stats.max;
        this.state.ratio = stats.ratio;
    }

    _onNotification({ detail: notifications }) {
        for (const { type, payload } of notifications || []) {
            if (type === "aih_agent/token_update") {
                this._onUpdate(payload);
            }
        }
    }

    _onUpdate(payload) {
        if (!payload) return;
        this.state.used = payload.used;
        this.state.max = payload.max;
        this.state.ratio = (payload.max ? payload.used / payload.max : 0);
    }
}
