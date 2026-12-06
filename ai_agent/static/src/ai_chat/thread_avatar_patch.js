/** @odoo-module **/

import { Thread } from "@mail/core/common/thread_model";
import { patch } from "@web/core/utils/patch";

/**
 * Header cửa sổ chat của kênh ai_chat hiện avatar của agent.
 *
 * Discuss chỉ lấy avatar người đối diện cho kênh `chat`; `ai_chat` rơi xuống avatar
 * mặc định của Discuss (mail/static/src/discuss/core/common/thread_model_patch.js,
 * getter `avatarUrl`). Kênh ai_chat có đúng hai thành viên (người dùng + agent), nên
 * `computeCorrespondent()` của Discuss đã trả về thành viên agent — chỉ cần dùng nó.
 */
patch(Thread.prototype, {
    get avatarUrl() {
        if (this.channel_type === "ai_chat" && this.correspondent) {
            return this.correspondent.avatarUrl;
        }
        return super.avatarUrl;
    },
});
