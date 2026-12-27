// This file is for popup notifications
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import Notifications from 'resource:///com/github/Aylur/ags/service/notifications.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
const { Box } = Widget;
import Notification from '../.commonwidgets/notification.js';

Notifications.popupTimeout = 4500;

export default ({
    onPopupAdded = null,
    onPopupsChanged = null,
} = {}) => Box({
    vertical: true,
    hpack: 'center',
    className: 'osd-notifs spacing-v-5-revealer',
    attribute: {
        'map': new Map(),
        'dismiss': (box, id, force = false) => {
            if (!id || !box.attribute.map.has(id))
                return;
            const notifWidget = box.attribute.map.get(id);
            if (notifWidget == null || (notifWidget.attribute?.hovered && !force))
                return; // cuz already destroyed or hovered

            box.attribute.map.delete(id);
            if (notifWidget.attribute?.destroyWithAnims) {
                notifWidget.attribute.destroyWithAnims();
            } else {
                notifWidget.revealChild = false;
                notifWidget.destroy();
                onPopupsChanged?.();
            }
        },
        'notify': (box, id) => {
            if (!id || Notifications.dnd) return;
            if (!Notifications.getNotification(id)) return;

            if (box.attribute.map.has(id)) {
                box.attribute.dismiss(box, id, true);
            }

            const notif = Notifications.getNotification(id);
            const newNotif = Notification({
                notifObject: notif,
                isPopup: true,
            });
            newNotif.connect('destroy', () => {
                if (box.attribute.map.get(id) === newNotif) {
                    box.attribute.map.delete(id);
                }
                Utils.timeout(20, () => onPopupsChanged?.());
            });
            box.attribute.map.set(id, newNotif);
            box.pack_end(newNotif, false, false, 0);
            box.show_all();
            if (onPopupAdded) {
                onPopupAdded(newNotif);
            } else {
                Utils.timeout(10, () => {
                    if (newNotif && !newNotif.is_destroyed) newNotif.revealChild = true;
                });
            }
        },
    },
    setup: (self) => self
        .hook(Notifications, (box, id) => box.attribute.notify(box, id), 'notified')
        .hook(Notifications, (box, id) => box.attribute.dismiss(box, id), 'dismissed')
        .hook(Notifications, (box, id) => box.attribute.dismiss(box, id, true), 'closed')
    ,
});
