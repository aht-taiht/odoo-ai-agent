/** @odoo-module **/

import { Component, onMounted, onWillUnmount, proxy, t, useProps } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

/**
 * Token gauge for an `aih_chat` Discuss channel, mounted above the composer
 * (see composer_patch.js): reads `used`/`max` from
 * `discuss.channel.get_token_stats` and subscribes to `aih_agent/token_update`
 * bus events for its own channel.
 *
 * Odoo 20 / OWL 3: props declared with `useProps`, state in `proxy()`.
 */
export class AiTokenGauge extends Component {
    static template = "aih_agent.AiTokenGauge";
    props = useProps({
        channelId: t.number(),
    });

    setup() {
        this.orm = useService("orm");
        this.busService = useService("bus_service");
        this.state = proxy({ used: 0, max: 0, ratio: 0 });
        this._onUpdate = this._onUpdate.bind(this);
        onMounted(() => {
            this._refresh();
            this.busService.subscribe("aih_agent/token_update", this._onUpdate);
        });
        onWillUnmount(() => {
            this.busService.unsubscribe("aih_agent/token_update", this._onUpdate);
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

    _onUpdate(payload) {
        // The session receives every channel's updates; keep ours.
        if (!payload || payload.channel_id !== this.props.channelId) return;
        this.state.used = payload.used;
        this.state.max = payload.max;
        this.state.ratio = (payload.max ? payload.used / payload.max : 0);
    }
}
