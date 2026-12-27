// test_notification_render.js
imports.gi.versions.Gtk = '3.0';
const { Gio, GLib, Gtk } = imports.gi;

imports.package.init({
    name: 'com.github.Aylur.ags',
    version: '1.9.0',
    prefix: '/usr/local',
    libdir: '/usr/local/lib/x86_64-linux-gnu',
});

const res = Gio.Resource.load('/usr/local/share/com.github.Aylur.ags/com.github.Aylur.ags.src.gresource');
Gio.resources_register(res);

Gtk.init(null);

globalThis.getString = (s) => s;
globalThis.userOptions = {
    animations: { durationSmall: 10, durationLarge: 20 },
    time: { format: '%H:%M', dateFormat: '%Y-%m-%d' },
};

const notifModule = await import('../modules/.commonwidgets/notification.js');
const Notification = notifModule.default;

print('Testing Notification widget creation with a standard valid notification object...');
try {
    const validNotif = {
        id: 1,
        summary: 'Standard Notification',
        body: 'Hello world',
        urgency: 'normal',
        actions: [{ id: 'ok', label: 'OK' }],
    };
    const widget = Notification({ notifObject: validNotif, isPopup: false });
    print('SUCCESS! Widget returned:', widget);
} catch (err) {
    print('FATAL RUNTIME ERROR in Notification component:');
    print(err.stack || err.message);
}
