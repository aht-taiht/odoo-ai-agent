/** @odoo-module **/

import { Thread } from "@mail/core/common/thread_model";
import { assignDefined } from "@mail/utils/common/misc";
import { patch } from "@web/core/utils/patch";
import { url } from "@web/core/utils/urls";

/**
 * Header cửa sổ chat của kênh aih_chat hiện avatar của agent.
 *
 * Discuss chỉ lấy avatar người đối diện cho kênh `chat`; `aih_chat` rơi xuống avatar
 * mặc định của Discuss. Kênh aih_chat có đúng hai thành viên (người dùng + agent), nên
 * `correspondent` của Discuss đã trả về thành viên agent — chỉ cần dùng nó.
 *
 * Odoo 17: ảnh của thread là getter `imgUrl` và loại kênh là `type`
 * (mail/static/src/discuss/core/common/thread_model_patch.js); 19 dùng `avatarUrl` và
 * `channel_type`. URL giống nhánh `chat` của Odoo 17.
 */
patch(Thread.prototype, {
    get imgUrl() {
        if (this.type === "aih_chat" && this.correspondent) {
            return url(
                `/web/image/res.partner/${this.correspondent.id}/avatar_128`,
                assignDefined({}, { unique: this.correspondent.write_date })
            );
        }
        return super.imgUrl;
    },
});
