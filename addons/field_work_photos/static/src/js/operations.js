/** @odoo-module **/
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";

registry.category("services").add("field_restricted_home", {
    async start() {
        if (await user.hasGroup("field_work_photos.group_restricted_operations")) {
            document.body.classList.add("o_field_restricted");
        }
    },
});
