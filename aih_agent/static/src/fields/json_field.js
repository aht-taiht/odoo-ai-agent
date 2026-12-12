/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { formatJson } from "@web/views/fields/formatters";

import { Component } from "@odoo/owl";

/**
 * Read-only display of a Json field, as Odoo 19's `json` field widget
 * (web/static/src/views/fields/json/json_field.js). Odoo 18 has no such widget:
 * `widget="json"` falls back to an empty field and the Tool Audit Log form showed
 * blank Arguments / Result. Registered under its own key so it cannot collide with
 * another addon that backports `json`.
 */
export class AihJsonField extends Component {
    static template = "aih_agent.JsonField";
    static props = {
        ...standardFieldProps,
    };
    get formattedValue() {
        return formatJson(this.props.record.data[this.props.name]);
    }
}

export const aihJsonField = {
    component: AihJsonField,
    displayName: _t("Json"),
    supportedTypes: ["json"],
};

registry.category("fields").add("aih_json", aihJsonField);
