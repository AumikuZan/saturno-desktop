const { GLib, Gtk, Gdk, Gio, GdkPixbuf } = imports.gi;
import Widget from 'resource:///com/github/Aylur/ags/widget.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';
import Applications from 'resource:///com/github/Aylur/ags/service/applications.js';
import Hyprland from 'resource:///com/github/Aylur/ags/service/hyprland.js';
import { barState } from '../../../variables.js';
import { BarOrientation } from '../orientation.js';
import {
    clientOriginWs,
    isClientMinimized,
    isClientStashed,
    getClientIcon,
    toggleClient,
    stashClient,
    popFromStash,
} from '../windowutils.js';
import {
    carrierItems,
    removeCarrierItem,
    clearCarrierItems,
    copyCarrierItemToClipboard,
    pasteFromSystemClipboard,
} from '../../../services/carrier.js';

/**
 * DockPopoverManager (POO)
 * Administra el Overlay modal de previsualización de ventanas (Window Picker)
 * y el cajón de la Caja de Transferencia (Stash Drawer).
 */
export class DockPopoverManager {
    constructor(monitor = 0, dockStateVar) {
        this.monitor = monitor;
        this.dockState = dockStateVar;
        this.orientation = new BarOrientation(dockStateVar || barState);
        this._popoverCloseTimer = null;

        this.cardContainer = Widget.Box({
            className: 'dock-popover-card-container',
            children: [],
        });

        this.overlayWindow = Widget.Window({
            monitor: this.monitor,
            name: `dockpreview${this.monitor}`,
            className: 'dock-popover-overlay',
            layer: 'overlay',
            exclusivity: 'ignore',
            visible: false,
            anchor: ['top', 'bottom', 'left', 'right'],
            child: Widget.EventBox({
                onPrimaryClick: () => this.close(),
                child: this.cardContainer,
            }),
        });
    }

    close() {
        if (this._popoverCloseTimer) {
            GLib.source_remove(this._popoverCloseTimer);
            this._popoverCloseTimer = null;
        }
        if (this.overlayWindow) {
            this.overlayWindow.visible = false;
        }
    }

    scheduleClose(delayMs = 350) {
        if (this._popoverCloseTimer) GLib.source_remove(this._popoverCloseTimer);
        this._popoverCloseTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delayMs, () => {
            this._popoverCloseTimer = null;
            if (this.overlayWindow) this.overlayWindow.visible = false;
            return GLib.SOURCE_REMOVE;
        });
    }

    cancelClose() {
        if (this._popoverCloseTimer) {
            GLib.source_remove(this._popoverCloseTimer);
            this._popoverCloseTimer = null;
        }
    }

    _positionCard(isStash = false) {
        const stateRef = this.dockState || barState;
        this.orientation.state = stateRef;
        const barSpec = this.orientation.resolve('bar');
        const pos = barSpec.pos || stateRef?.value?.pos || 'bottom';
        const thickness = Number(stateRef?.value?.thickness) || 44;
        const gap = Number(stateRef?.value?.gap) || 0;
        const clearance = thickness + gap + 12;
        const screenGap = 16;

        this.cardContainer.css = '';

        // Usar la tabla de orientación igual que el menú de notificaciones/Saturno,
        // saliendo centrado (enmedio) respecto al borde de la barra anfitriona.
        if (pos === 'left') {
            this.cardContainer.hpack = 'start';
            this.cardContainer.vpack = 'center';
            this.cardContainer.margin_start = clearance;
            this.cardContainer.margin_end = screenGap;
            this.cardContainer.margin_top = screenGap;
            this.cardContainer.margin_bottom = screenGap;
        } else if (pos === 'right') {
            this.cardContainer.hpack = 'end';
            this.cardContainer.vpack = 'center';
            this.cardContainer.margin_end = clearance;
            this.cardContainer.margin_start = screenGap;
            this.cardContainer.margin_top = screenGap;
            this.cardContainer.margin_bottom = screenGap;
        } else if (pos === 'top') {
            this.cardContainer.vpack = 'start';
            this.cardContainer.hpack = 'center';
            this.cardContainer.margin_top = clearance;
            this.cardContainer.margin_bottom = screenGap;
            this.cardContainer.margin_start = screenGap;
            this.cardContainer.margin_end = screenGap;
        } else {
            this.cardContainer.vpack = 'end';
            this.cardContainer.hpack = 'center';
            this.cardContainer.margin_bottom = clearance;
            this.cardContainer.margin_top = screenGap;
            this.cardContainer.margin_start = screenGap;
            this.cardContainer.margin_end = screenGap;
        }
    }

    openWindowPicker(group, isVertical) {
        if (!this.cardContainer || !this.overlayWindow) return;
        this.cancelClose();

        const { clients, pinned, iconName, appName } = group;
        const activeAddress = Hyprland.active.client?.address;
        const monitors = Hyprland.monitors || [];
        const monObj = monitors.find(m => m.id === this.monitor) || monitors[this.monitor];
        const activeWs = monObj?.activeWorkspace?.id || Hyprland.active.workspace?.id || 1;
        const isHorizontalLayout = this.dockState?.value?.pos === 'bottom' || this.dockState?.value?.pos === 'top';

        const header = Widget.Box({
            className: 'dock-popover-header spacing-h-8',
            children: [
                Widget.Icon({ icon: iconName, size: 22 }),
                Widget.Label({
                    className: 'dock-popover-title txt-bold',
                    label: `${appName} (${clients.length})`,
                    xalign: 0,
                    hexpand: true,
                }),
                Widget.Button({
                    className: 'dock-popover-close-btn',
                    tooltipText: 'Cerrar',
                    onClicked: () => this.close(),
                    child: Widget.Label({ label: '✕' }),
                }),
            ],
        });

        const windowCards = clients.map((client, idx) => {
            const isMin = isClientMinimized(client);
            const isActive = activeAddress && activeAddress === client.address;
            const title = client.title || `${appName} #${idx + 1}`;

            let statusText = 'En fondo';
            let statusClass = 'status-running';
            if (isMin) {
                statusText = 'Minimizada';
                statusClass = 'status-minimized';
            } else if (isActive) {
                statusText = 'Activa';
                statusClass = 'status-active';
            }

            const cleanAddr = client.address ? client.address.replace(/^0x/, '') : '';
            const snapFile = `/tmp/ags_snap_${cleanAddr}.png`;
            const hasSnap = GLib.file_test(snapFile, GLib.FileTest.EXISTS);

            const titleLabel = Widget.Label({
                className: 'dock-window-card-title',
                label: title,
                truncate: 'end',
                maxWidthChars: isHorizontalLayout ? 16 : 22,
                xalign: 0,
                hexpand: true,
            });

            const stashBtn = Widget.Button({
                className: 'dock-window-action-btn dock-btn-stash',
                tooltipText: 'Mover a la Caja de transferencia',
                child: Widget.Icon({ icon: 'folder-download-symbolic', size: 14 }),
                onClicked: () => {
                    stashClient(client, Hyprland);
                    this.close();
                },
            });

            const closeBtn = Widget.Button({
                className: 'dock-window-action-btn dock-btn-close',
                tooltipText: 'Cerrar esta ventana',
                child: Widget.Label({ label: '✕' }),
                onClicked: () => {
                    Hyprland.messageAsync(`dispatch closewindow address:${client.address}`).catch(print);
                    this.close();
                },
            });

            const cardTop = Widget.Box({
                className: 'dock-card-topbar spacing-h-4',
                children: [
                    Widget.Icon({ icon: getClientIcon(client), size: 15 }),
                    titleLabel,
                    stashBtn,
                    closeBtn,
                ],
            });

            const previewBody = hasSnap ? Widget.Box({
                className: 'dock-preview-snapshot',
                css: `background-image: url('${snapFile}'); background-size: cover; background-repeat: no-repeat; background-position: center;`,
                vexpand: true,
                hexpand: true,
            }) : Widget.Box({
                className: 'dock-preview-content',
                hpack: 'center',
                vpack: 'center',
                vexpand: true,
                children: [
                    Widget.Icon({
                        icon: getClientIcon(client),
                        size: 28,
                        className: 'dock-preview-icon',
                    }),
                ],
            });

            const statusBadge = Widget.Label({
                className: `dock-preview-badge ${statusClass}`,
                label: statusText,
                hpack: 'center',
                vpack: 'end',
            });

            return Widget.Button({
                className: `dock-window-card ${isActive ? 'card-active' : ''} ${isMin ? 'card-minimized' : ''}`,
                child: Widget.Box({
                    vertical: true,
                    className: 'spacing-v-4',
                    children: [cardTop, previewBody, statusBadge],
                }),
                onClicked: () => {
                    toggleClient(client, Hyprland, activeWs);
                    this.close();
                },
            });
        });

        const newWindowBtn = Widget.Button({
            className: 'dock-popover-new-btn spacing-h-5',
            child: Widget.Box({
                hpack: 'center',
                className: 'spacing-h-4',
                children: [
                    Widget.Label({ label: '+' }),
                    Widget.Label({ label: 'Abrir otra ventana' }),
                ],
            }),
            onClicked: () => {
                const id = (pinned?.id || clients[0]?.class || '').toLowerCase();
                const doLaunch = () => {
                    if (id.includes('code')) {
                        Utils.execAsync(['code', '--new-window']).catch(print);
                    } else if (id.includes('firefox')) {
                        Utils.execAsync(['firefox', '--new-window']).catch(print);
                    } else {
                        const app = id ? Applications.query(id)?.[0] : null;
                        if (app) app.launch();
                        else if (id) Utils.execAsync(['gtk-launch', id]).catch(print);
                    }
                };
                const monitors = Hyprland.monitors || [];
                const monObj = monitors.find(m => m.id === this.monitor) || monitors[this.monitor];
                const monRef = monObj?.name ?? this.monitor;
                Hyprland.messageAsync(`dispatch focusmonitor ${monRef}`)
                    .then(doLaunch)
                    .catch(doLaunch);
                this.close();
            },
        });

        const cardsContainer = Widget.Box({
            vertical: !isHorizontalLayout,
            className: isHorizontalLayout ? 'spacing-h-8' : 'spacing-v-6',
            children: windowCards,
        });

        const cardBox = Widget.EventBox({
            onHover: () => this.cancelClose(),
            onHoverLost: () => this.scheduleClose(350),
            child: Widget.Box({
                className: 'dock-popover-card spacing-v-6',
                vertical: true,
                children: [
                    header,
                    Widget.Scrollable({
                        className: 'dock-popover-scrollable',
                        vscroll: isHorizontalLayout ? 'never' : 'automatic',
                        hscroll: isHorizontalLayout ? 'automatic' : 'never',
                        setup: (self) => {
                            self.set_max_content_height(340);
                            self.set_propagate_natural_height(true);
                        },
                        child: cardsContainer,
                    }),
                    newWindowBtn,
                ],
            }),
        });

        this.cardContainer.children = [cardBox];
        this._positionCard(false);
        this.overlayWindow.visible = true;
    }

    openStashMenu(isVertical = false) {
        const allClients = (Hyprland.clients || []).filter(c => c && c.pid !== -1 && c.class);
        const stashedClients = allClients.filter(c => isClientStashed(c));
        return this.openStashDrawer(stashedClients, isVertical);
    }

    _buildCarrierClipboardCard(item) {
        const isImg = item.kind === 'image' && item.path;
        let preview = null;
        if (isImg) {
            try {
                const pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(item.path, 344, 152, true);
                if (pb) {
                    const img = new Gtk.Image();
                    img.set_from_pixbuf(pb);
                    preview = Widget.Box({
                        className: 'dock-carrier-thumb-wrap',
                        hpack: 'fill',
                        child: Widget.Box({
                            hpack: 'center',
                            vpack: 'center',
                            hexpand: true,
                            child: img,
                        }),
                    });
                }
            } catch (_) {}
        }

        const iconName = isImg
            ? 'image-x-generic-symbolic'
            : (item.kind === 'link' ? 'web-browser-symbolic' : (item.path ? 'text-x-generic-symbolic' : 'edit-copy-symbolic'));
        const badgeText = isImg ? 'IMAGEN' : (item.kind === 'link' ? 'ENLACE' : (item.path ? 'ARCHIVO' : 'TEXTO'));

        const iconBadge = Widget.Box({
            className: `dock-carrier-icon-pill kind-${item.kind || 'text'}`,
            hpack: 'center',
            vpack: 'center',
            child: Widget.Icon({ icon: iconName, size: 16 }),
        });

        const titleLbl = Widget.Label({
            className: 'dock-carrier-card-title',
            label: item.title || 'Elemento',
            truncate: 'end',
            maxWidthChars: 24,
            xalign: 0,
        });
        const subLbl = Widget.Label({
            className: 'dock-carrier-card-sub',
            label: `${badgeText}${item.subtitle ? ' · ' + item.subtitle : ''}`,
            truncate: 'end',
            maxWidthChars: 30,
            xalign: 0,
        });

        const copyBtn = Widget.Button({
            className: 'dock-carrier-mini-btn btn-accent',
            tooltipText: 'Copiar al portapapeles',
            child: Widget.Icon({ icon: 'edit-copy-symbolic', size: 14 }),
            onClicked: () => copyCarrierItemToClipboard(item),
        });
        const openBtn = item.path || item.kind === 'link' ? Widget.Button({
            className: 'dock-carrier-mini-btn',
            tooltipText: 'Abrir',
            child: Widget.Icon({ icon: 'document-open-symbolic', size: 14 }),
            onClicked: () => {
                const target = item.path || item.text;
                if (target) Utils.execAsync(['xdg-open', target]).catch(print);
                this.close();
            },
        }) : null;
        const delBtn = Widget.Button({
            className: 'dock-carrier-mini-btn btn-danger',
            tooltipText: 'Quitar del Carrier',
            child: Widget.Icon({ icon: 'user-trash-symbolic', size: 14 }),
            onClicked: () => removeCarrierItem(item.id),
        });

        const topRow = Widget.Box({
            className: 'spacing-h-8',
            children: [
                iconBadge,
                Widget.Box({
                    vertical: true,
                    hexpand: true,
                    vpack: 'center',
                    children: [titleLbl, subLbl],
                }),
                Widget.Box({
                    className: 'spacing-h-4',
                    vpack: 'center',
                    children: [copyBtn, ...(openBtn ? [openBtn] : []), delBtn],
                }),
            ],
        });

        const cardInner = Widget.Box({
            className: 'dock-carrier-item-card spacing-v-8',
            vertical: true,
            children: preview ? [preview, topRow] : [topRow],
        });

        // Permitir arrastrar la foto/archivo/texto desde el Carrier hacia otra aplicación
        const evBox = Widget.EventBox({
            child: cardInner,
        });
        try {
            const targets = item.path
                ? [Gtk.TargetEntry.new('text/uri-list', 0, 1), Gtk.TargetEntry.new('UTF8_STRING', 0, 2)]
                : [Gtk.TargetEntry.new('UTF8_STRING', 0, 2), Gtk.TargetEntry.new('text/plain', 0, 2)];
            evBox.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, targets, Gdk.DragAction.COPY);
            evBox.connect('drag-data-get', (_w, _ctx, selData, info) => {
                if (item.path && info === 1) {
                    const uri = Gio.File.new_for_path(item.path).get_uri();
                    selData.set_uris([uri]);
                } else {
                    selData.set_text(item.text || item.path || '', -1);
                }
            });
        } catch (_) {}

        return evBox;
    }

    openStashDrawer(stashedClients = [], isVertical = false) {
        if (!this.cardContainer || !this.overlayWindow) return;
        this.cancelClose();

        const monitors = Hyprland.monitors || [];
        const monObj = monitors.find(m => m.id === this.monitor) || monitors[this.monitor];
        const activeWs = monObj?.activeWorkspace?.id || Hyprland.active.workspace?.id || 1;

        const headerSub = Widget.Label({
            className: 'dock-carrier-header-sub',
            xalign: 0,
        });

        const clearBtn = Widget.Button({
            className: 'dock-carrier-header-btn',
            tooltipText: 'Limpiar portapapeles del Carrier',
            onClicked: () => clearCarrierItems(),
            child: Widget.Icon({ icon: 'edit-clear-all-symbolic', size: 15 }),
            setup: (self) => {
                if (typeof self.set_no_show_all === 'function') self.set_no_show_all(true);
            },
        });

        const syncHeaderMeta = () => {
            const cLen = Array.isArray(carrierItems.value) ? carrierItems.value.length : 0;
            const wLen = stashedClients.length;
            headerSub.label = `${wLen} ${wLen === 1 ? 'ventana' : 'ventanas'} · ${cLen} en portapapeles`;
            clearBtn.visible = cLen > 0;
        };
        syncHeaderMeta();

        const pasteBtn = Widget.Button({
            className: 'dock-carrier-pill-btn',
            tooltipText: 'Capturar portapapeles actual',
            onClicked: () => pasteFromSystemClipboard().catch(print),
            child: Widget.Box({
                className: 'spacing-h-5',
                children: [
                    Widget.Icon({ icon: 'edit-paste-symbolic', size: 14 }),
                    Widget.Label({ label: 'Pegar' }),
                ],
            }),
        });

        const header = Widget.Box({
            className: 'dock-carrier-header spacing-h-10',
            children: [
                Widget.Box({
                    className: 'dock-carrier-hero-icon',
                    hpack: 'center',
                    vpack: 'center',
                    child: Widget.Icon({ icon: 'folder-download-symbolic', size: 20, hpack: 'center', vpack: 'center', hexpand: true, vexpand: true }),
                }),
                Widget.Box({
                    vertical: true,
                    hexpand: true,
                    vpack: 'center',
                    children: [
                        Widget.Label({
                            className: 'dock-carrier-header-title',
                            label: 'Carrier',
                            xalign: 0,
                        }),
                        headerSub,
                    ],
                }),
                pasteBtn,
                clearBtn,
                Widget.Button({
                    className: 'dock-carrier-header-btn',
                    tooltipText: 'Cerrar',
                    onClicked: () => this.close(),
                    child: Widget.Icon({ icon: 'window-close-symbolic', size: 15 }),
                }),
            ],
        });

        const stashedList = stashedClients.map(client => {
            const title = client.title || client.class || 'Ventana';
            const originWs = clientOriginWs.get(client.address) || '?';

            const popBtn = Widget.Button({
                className: 'dock-carrier-pill-btn btn-accent',
                tooltipText: `Traer al escritorio ${activeWs}`,
                child: Widget.Box({
                    className: 'spacing-h-4',
                    children: [
                        Widget.Icon({ icon: 'go-down-symbolic', size: 13 }),
                        Widget.Label({ label: 'Traer' }),
                    ],
                }),
                onClicked: () => {
                    popFromStash(client, Hyprland, activeWs);
                    this.close();
                },
            });

            return Widget.Button({
                className: 'dock-carrier-app-card',
                child: Widget.Box({
                    className: 'spacing-h-10',
                    children: [
                        Widget.Box({
                            className: 'dock-carrier-app-avatar',
                            hpack: 'center',
                            vpack: 'center',
                            child: Widget.Icon({ icon: getClientIcon(client), size: 22 }),
                        }),
                        Widget.Box({
                            vertical: true,
                            hexpand: true,
                            vpack: 'center',
                            children: [
                                Widget.Label({
                                    className: 'dock-carrier-card-title',
                                    label: title,
                                    truncate: 'end',
                                    maxWidthChars: 24,
                                    xalign: 0,
                                }),
                                Widget.Label({
                                    className: 'dock-carrier-card-sub',
                                    label: `Escritorio ${originWs} → ${activeWs}`,
                                    xalign: 0,
                                }),
                            ],
                        }),
                        popBtn,
                    ],
                }),
                onClicked: () => {
                    popFromStash(client, Hyprland, activeWs);
                    this.close();
                },
            });
        });

        const stashActiveBtn = Widget.Button({
            className: 'dock-carrier-footer-btn',
            hexpand: true,
            child: Widget.Box({
                hpack: 'center',
                className: 'spacing-h-6',
                children: [
                    Widget.Icon({ icon: 'folder-download-symbolic', size: 15 }),
                    Widget.Label({ label: 'Guardar ventana activa' }),
                ],
            }),
            onClicked: () => {
                const active = Hyprland.active.client;
                if (active?.address) stashClient(active, Hyprland);
                this.close();
            },
        });

        const popAllBtn = Widget.Button({
            className: 'dock-carrier-footer-btn btn-accent',
            visible: stashedClients.length > 1,
            setup: (self) => {
                if (typeof self.set_no_show_all === 'function') self.set_no_show_all(true);
            },
            child: Widget.Box({
                hpack: 'center',
                className: 'spacing-h-6',
                children: [
                    Widget.Icon({ icon: 'go-down-symbolic', size: 15 }),
                    Widget.Label({ label: `Traer todas (${stashedClients.length})` }),
                ],
            }),
            onClicked: () => {
                for (const c of stashedClients) popFromStash(c, Hyprland, activeWs);
                this.close();
            },
        });

        const clipBox = Widget.Box({
            vertical: true,
            className: 'spacing-v-8',
        });
        const rebuildClipBox = () => {
            syncHeaderMeta();
            const items = Array.isArray(carrierItems.value) ? carrierItems.value : [];
            clipBox.children = [
                Widget.Box({
                    className: 'dock-carrier-section-row',
                    children: [
                        Widget.Label({
                            className: 'dock-carrier-section-title',
                            label: 'PORTAPAPELES Y ARCHIVOS',
                            xalign: 0,
                            hexpand: true,
                        }),
                        Widget.Label({
                            className: 'dock-carrier-count-chip',
                            label: `${items.length}`,
                        }),
                    ],
                }),
                ...(items.length > 0
                    ? items.map(it => this._buildCarrierClipboardCard(it))
                    : [Widget.Box({
                        className: 'dock-carrier-empty-drop spacing-v-4',
                        vertical: true,
                        hpack: 'fill',
                        children: [
                            Widget.Icon({ icon: 'image-x-generic-symbolic', size: 22, className: 'dock-carrier-empty-icon' }),
                            Widget.Label({
                                className: 'dock-carrier-empty-text',
                                label: 'Arrastra fotos, archivos o texto al Carrier',
                                xalign: 0.5,
                            }),
                        ],
                    })]),
            ];
        };
        rebuildClipBox();
        clipBox.hook(carrierItems, rebuildClipBox);

        const appsSection = Widget.Box({
            vertical: true,
            className: 'spacing-v-8',
            children: [
                Widget.Box({
                    className: 'dock-carrier-section-row',
                    children: [
                        Widget.Label({
                            className: 'dock-carrier-section-title',
                            label: 'VENTANAS EN TRÁNSITO',
                            xalign: 0,
                            hexpand: true,
                        }),
                        Widget.Label({
                            className: 'dock-carrier-count-chip',
                            label: `${stashedClients.length}`,
                        }),
                    ],
                }),
                ...(stashedClients.length > 0
                    ? stashedList
                    : [Widget.Box({
                        className: 'dock-carrier-empty-drop spacing-v-4',
                        vertical: true,
                        hpack: 'fill',
                        children: [
                            Widget.Label({
                                className: 'dock-carrier-empty-text',
                                label: 'Sin ventanas guardadas',
                                xalign: 0.5,
                            }),
                        ],
                    })]),
                Widget.Box({
                    className: 'spacing-h-6',
                    children: [stashActiveBtn, popAllBtn],
                }),
            ],
        });

        const cardBox = Widget.EventBox({
            onHover: () => this.cancelClose(),
            onHoverLost: () => this.scheduleClose(450),
            child: Widget.Box({
                className: 'dock-popover-card dock-carrier-panel spacing-v-12',
                vertical: true,
                children: [
                    header,
                    Widget.Scrollable({
                        className: 'dock-popover-scrollable dock-carrier-scroll',
                        vscroll: 'automatic',
                        hscroll: 'never',
                        setup: (self) => {
                            self.set_max_content_height(500);
                            self.set_propagate_natural_height(true);
                        },
                        child: Widget.Box({
                            vertical: true,
                            className: 'spacing-v-14 dock-carrier-body',
                            children: [clipBox, appsSection],
                        }),
                    }),
                ],
            }),
        });

        this.cardContainer.children = [cardBox];
        this._positionCard(true);
        this.overlayWindow.visible = true;
    }

    setActiveState(stateVar) {
        if (stateVar) {
            this.dockState = stateVar;
        }
    }

    getWindow() {
        return this.overlayWindow;
    }
}

const _sharedPopovers = new Map();

export function getSharedDockPopover(monitor = 0, fallbackStateVar = null) {
    if (!_sharedPopovers.has(monitor)) {
        _sharedPopovers.set(monitor, new DockPopoverManager(monitor, fallbackStateVar));
    } else if (fallbackStateVar && !_sharedPopovers.get(monitor).dockState) {
        _sharedPopovers.get(monitor).setActiveState(fallbackStateVar);
    }
    return _sharedPopovers.get(monitor);
}

