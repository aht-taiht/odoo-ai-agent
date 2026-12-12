/** @odoo-module **/

import { Thread } from "@mail/core/common/thread_model";
import { patch } from "@web/core/utils/patch";

/**
 * Header cửa sổ chat của kênh aih_chat hiện avatar của agent.
 *
 * Discuss chỉ lấy avatar người đối diện cho kênh `chat`; `aih_chat` rơi xuống avatar
 * mặc định của Discuss (mail/static/src/discuss/core/common/thread_model_patch.js,
 * getter `avatarUrl`). Kênh aih_chat có đúng hai thành viên (người dùng + agent), nên
 * `computeCorrespondent()` của Discuss đã trả về thành viên agent — chỉ cần dùng nó.
 *
 * Odoo 18: thành viên (ChannelMember) chưa có getter `avatarUrl` như 19, ảnh nằm ở
 * `persona` — đúng như Discuss 18 làm cho kênh `chat`.
 */
patch(Thread.prototype, {
    get avatarUrl() {
        if (this.channel_type === "aih_chat" && this.correspondent) {
            return this.correspondent.persona.avatarUrl;
        }
        return super.avatarUrl;
    },
});
