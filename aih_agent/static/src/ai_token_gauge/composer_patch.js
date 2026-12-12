/** @odoo-module **/

import { Composer } from "@mail/core/common/composer";
import { patch } from "@web/core/utils/patch";

import { AiTokenGauge } from "./gauge";

// The composer is shared by Discuss and chat windows, so one patch shows the
// gauge in both; the template only renders it for aih_chat channels.
patch(Composer, {
    components: { ...Composer.components, AiTokenGauge },
});
