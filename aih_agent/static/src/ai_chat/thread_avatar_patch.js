/** @odoo-module **/

import { DiscussChannel } from "@mail/discuss/core/common/discuss_channel_model";
import { patch } from "@web/core/utils/patch";

/**
 * Header cửa sổ chat của kênh aih_chat hiện avatar của agent.
 *
 * Odoo 20 tách kênh khỏi Thread: `channel_type`, `correspondent` và `avatarUrl` nằm trên
 * model `discuss.channel` của store (mail/static/src/discuss/core/common/discuss_channel_model.js),
 * Thread chỉ chuyển tiếp `this.channel?.avatarUrl`. Kênh aih_chat có đúng hai thành viên
 * (người dùng + agent), nên `correspondent` là thành viên agent — dùng ảnh của nó, như bản 19,
 * thay vì phụ thuộc vào việc kênh có ảnh riêng (avatar_cache_key) hay không.
 */
patch(DiscussChannel.prototype, {
    get avatarUrl() {
        if (this.channel_type === "aih_chat" && this.correspondent) {
            return this.correspondent.avatarUrl;
        }
        return super.avatarUrl;
    },
});
