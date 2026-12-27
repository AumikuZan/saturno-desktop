const { Gdk } = imports.gi;
import App from 'resource:///com/github/Aylur/ags/app.js';
import Variable from 'resource:///com/github/Aylur/ags/variable.js';
import {
    savePositions,
    loadPositions,
    normalizeModulesList,
    sortBarIds,
    getNextBarId,
    getInitialExtraBarState,
    removePositionKey,
} from './positions.js';
import { ExtraBarWindow } from './main.js';

/**
 * PanelRegistry (POO Singleton)
 * Administra el ciclo de vida y la configuración de todas las barras y docks del sistema.
 */
class PanelRegistry {
    constructor() {
        this._panels = new Map();
        this._panelGroups = new Map();
    }

    /**
     * Registra una instancia de Panel (soporta múltiples monitores por id)
     * @param {string} id - Identificador ('bar', 'dock', 'lateral')
     * @param {Panel} panelInstance - Instancia de la clase Panel
     */
    register(id, panelInstance) {
        if (!this._panels.has(id) || panelInstance?.monitor === 0) {
            this._panels.set(id, panelInstance);
        }
        if (!this._panelGroups.has(id)) {
            this._panelGroups.set(id, new Set());
        }
        this._panelGroups.get(id).add(panelInstance);
    }

    /**
     * Obtiene una instancia registrada por su ID
     */
    get(id) {
        return this._panels.get(id);
    }

    getAll(id) {
        return Array.from(this._panelGroups.get(id) || []);
    }

    getAllPanels() {
        const all = [];
        for (const group of this._panelGroups.values()) {
            for (const p of group) {
                all.push(p);
            }
        }
        return all;
    }

    getBarIds() {
        return sortBarIds(Array.from(this._panels.keys()));
    }

    async addBar(options = {}) {
        const id = options.id || getNextBarId();
        if (this._panels.has(id)) return id;

        const initState = {
            ...getInitialExtraBarState(id),
            ...(options.state || {}),
        };
        const stateVar = Variable(initState);
        savePositions(id, stateVar.value);

        const nMonitors = Gdk.Display.get_default()?.get_n_monitors() || 1;
        const mNum = /^bar(\d+)$/.exec(id);
        const displayName = options.displayName || (mNum ? `Barra ${mNum[1]}` : id);

        for (let m = 0; m < nMonitors; m++) {
            const win = await ExtraBarWindow(id, m, stateVar, displayName);
            if (win) App.addWindow(win);
        }

        if (globalThis.editMode?.value && globalThis.selectEditBar) {
            globalThis.selectEditBar(id);
        }
        return id;
    }

    removeBar(id) {
        if (!id || id === 'bar') return false;
        const panels = this.getAll(id);
        if (panels.length === 0) {
            removePositionKey(id);
            return true;
        }

        // Si la barra tiene módulos, moverlos a la Barra 1 ('bar') para no perder widgets ni apps
        const primary = this._panels.get(id) || panels[0];
        const mods = normalizeModulesList(primary?.state?.value?.modules, []);
        for (const m of mods) {
            this.moveModule(m.id, id, 'bar', m.slot || 'center');
        }

        for (const p of panels) {
            try {
                const win = p.getWindow?.();
                if (win) {
                    win._destroyed = true;
                    try { win.exclusivity = 'ignore'; } catch (_) {}
                    try { win.visible = false; } catch (_) {}
                    try { App.removeWindow(win); } catch (_) {}
                }
            } catch (_) {}
        }
        this._panels.delete(id);
        this._panelGroups.delete(id);
        removePositionKey(id);

        if (globalThis.editSelectedBar?.value === id && globalThis.selectEditBar) {
            globalThis.selectEditBar('bar');
        }
        return true;
    }

    _syncStateInMemory(id, nextState) {
        const panels = this.getAll(id);
        const primary = this._panels.get(id) || panels[0];
        if (primary?.state) {
            primary.state.value = nextState;
        }
        for (const p of panels) {
            if (p.state && p.state !== primary?.state) {
                p.state.value = nextState;
            }
            p.syncModules?.();
            p.apply?.();
        }
    }

    /**
     * Actualiza las propiedades de un panel en TODOS los monitores y persiste en positions.json
     */
    set(id, patch) {
        const panels = this.getAll(id);
        const primary = this._panels.get(id) || panels[0];
        if (primary && primary.state) {
            const nextVal = { ...primary.state.value, ...patch };
            primary.state.value = nextVal;
            savePositions(id, nextVal);
            for (const p of panels) {
                if (p.state && p.state !== primary.state) {
                    p.state.value = nextVal;
                }
                p.apply();
            }
            return nextVal;
        }

        // Si el panel no está en memoria pero existe en archivo
        savePositions(id, patch);
        return patch;
    }

    /**
     * Retorna todas las configuraciones actuales
     */
    getAllStates() {
        const result = {};
        for (const [id, panel] of this._panels.entries()) {
            result[id] = panel.state?.value || {};
        }
        return result;
    }

    /**
     * Mueve una microapp entre barras y persiste el cambio en positions.json.
     */
    moveModule(moduleId, fromBarId, toBarId, slot = 'center') {
        if (!moduleId || !fromBarId || !toBarId) return false;
        const cleanSlot = ['start', 'center', 'end'].includes(slot) ? slot : 'center';
        const positions = loadPositions() || {};

        const getState = (bid) => {
            const p = this._panels.get(bid);
            const base = positions[bid] || (p?.state?.value ? { ...p.state.value } : {});
            return { ...base, modules: normalizeModulesList(base.modules || p?.state?.value?.modules, []) };
        };

        const srcState = getState(fromBarId);
        const dstState = fromBarId === toBarId ? srcState : getState(toBarId);

        srcState.modules = srcState.modules.filter(m => m.id !== moduleId);
        dstState.modules = [...dstState.modules.filter(m => m.id !== moduleId), { id: moduleId, slot: cleanSlot }];

        if (moduleId === 'dockapps' && fromBarId !== toBarId) {
            const srcPinned = Array.isArray(srcState.pinned) ? srcState.pinned : [];
            const dstPinned = Array.isArray(dstState.pinned) ? dstState.pinned : [];
            const merged = [...dstPinned];
            for (const pid of srcPinned) {
                if (!merged.includes(pid)) merged.push(pid);
            }
            dstState.pinned = merged;
            srcState.pinned = [];
        }

        if (fromBarId !== toBarId) {
            savePositions(fromBarId, srcState);
            savePositions(toBarId, dstState);
            this._syncStateInMemory(fromBarId, srcState);
            this._syncStateInMemory(toBarId, dstState);
        } else {
            savePositions(toBarId, dstState);
            this._syncStateInMemory(toBarId, dstState);
        }
        if (globalThis.updateDockApps) {
            globalThis.updateDockApps();
        }
        return true;
    }

    setModuleSlot(barId, moduleId, slot = 'center') {
        if (!barId || !moduleId) return false;
        const cleanSlot = ['start', 'center', 'end'].includes(slot) ? slot : 'center';
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const modules = normalizeModulesList(base.modules || primary?.state?.value?.modules, []);
        let found = false;
        const nextMods = modules.map(m => {
            if (m.id === moduleId) {
                found = true;
                return { ...m, slot: cleanSlot };
            }
            return m;
        });
        if (!found) nextMods.push({ id: moduleId, slot: cleanSlot });

        const nextState = { ...(primary?.state?.value || base), modules: nextMods };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        return true;
    }

    setModuleConfig(barId, moduleId, patch = {}) {
        if (!barId || !moduleId || !patch || typeof patch !== 'object') return false;
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const modules = normalizeModulesList(base.modules || primary?.state?.value?.modules, []);
        let found = false;
        const nextMods = modules.map(m => {
            if (m.id === moduleId) {
                found = true;
                return { ...m, ...patch, id: moduleId };
            }
            return m;
        });
        if (!found) return false;

        const nextState = { ...(primary?.state?.value || base), modules: nextMods };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        return true;
    }

    addModule(barId, moduleId, slot = 'center') {
        if (!barId || !moduleId) return false;
        const cleanSlot = ['start', 'center', 'end'].includes(slot) ? slot : 'center';
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const modules = normalizeModulesList(base.modules || primary?.state?.value?.modules, []);
        if (modules.some(m => m.id === moduleId)) return true;

        const nextMods = [...modules, { id: moduleId, slot: cleanSlot }];
        const nextState = { ...(primary?.state?.value || base), modules: nextMods };
        if ((moduleId === 'dockapps' || moduleId === 'barapps') && (!Array.isArray(nextState.pinned) || nextState.pinned.length === 0)) {
            nextState.pinned = ['firefox', 'code', 'kitty', 'dolphin'];
        }
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        if (globalThis.updateDockApps) {
            globalThis.updateDockApps();
        }
        return true;
    }

    removeModule(barId, moduleId) {
        if (!barId || !moduleId) return false;
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const modules = normalizeModulesList(base.modules || primary?.state?.value?.modules, []);
        const nextMods = modules.filter(m => m.id !== moduleId);
        if (nextMods.length === modules.length) return false;

        const nextState = { ...(primary?.state?.value || base), modules: nextMods };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        if (globalThis.editSelectedItem?.value?.barId === barId && globalThis.editSelectedItem?.value?.moduleId === moduleId) {
            globalThis.selectEditBar?.(barId);
        }
        return true;
    }

    pinApp(barId, appId) {
        const cleanApp = String(appId || '').trim().toLowerCase();
        if (!barId || !cleanApp) return false;
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const pinned = Array.isArray(base.pinned) ? [...base.pinned] : [];
        if (pinned.includes(cleanApp)) return true;
        pinned.push(cleanApp);
        const nextState = { ...(primary?.state?.value || base), pinned };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        if (globalThis.updateDockApps) globalThis.updateDockApps();
        return true;
    }

    unpinApp(barId, appId) {
        const cleanApp = String(appId || '').trim().toLowerCase();
        if (!barId || !cleanApp) return false;
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const pinned = (Array.isArray(base.pinned) ? base.pinned : []).filter(a => String(a).toLowerCase() !== cleanApp);
        const nextState = { ...(primary?.state?.value || base), pinned };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        if (globalThis.updateDockApps) globalThis.updateDockApps();
        return true;
    }

    nudgeModuleOrder(barId, moduleId, delta = 1) {
        if (!barId || !moduleId) return false;
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const modules = normalizeModulesList(base.modules || primary?.state?.value?.modules, []);
        const idx = modules.findIndex(m => m.id === moduleId);
        if (idx === -1) return false;

        const targetSlot = modules[idx].slot;
        const sameSlotIndices = modules
            .map((m, i) => (m.slot === targetSlot ? i : -1))
            .filter(i => i !== -1);
        const posInSlot = sameSlotIndices.indexOf(idx);
        const swapPos = posInSlot + (delta < 0 ? -1 : 1);
        if (swapPos < 0 || swapPos >= sameSlotIndices.length) return false;

        const swapIdx = sameSlotIndices[swapPos];
        const nextMods = [...modules];
        const tmp = nextMods[idx];
        nextMods[idx] = nextMods[swapIdx];
        nextMods[swapIdx] = tmp;

        const nextState = { ...(primary?.state?.value || base), modules: nextMods };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        return true;
    }

    addModule(barId, moduleId, slot = 'center') {
        if (!barId || !moduleId) return false;
        const cleanSlot = ['start', 'center', 'end'].includes(slot) ? slot : 'center';
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const modules = normalizeModulesList(base.modules || primary?.state?.value?.modules, []);
        if (modules.some(m => m.id === moduleId)) return true;

        const nextMods = [...modules, { id: moduleId, slot: cleanSlot }];
        const nextState = { ...(primary?.state?.value || base), modules: nextMods };
        if ((moduleId === 'dockapps' || moduleId === 'barapps') && (!Array.isArray(nextState.pinned) || nextState.pinned.length === 0)) {
            nextState.pinned = ['firefox', 'code', 'kitty', 'dolphin'];
        }
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        if (globalThis.updateDockApps) {
            globalThis.updateDockApps();
        }
        return true;
    }

    removeModule(barId, moduleId) {
        if (!barId || !moduleId) return false;
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const modules = normalizeModulesList(base.modules || primary?.state?.value?.modules, []);
        const nextMods = modules.filter(m => m.id !== moduleId);
        if (nextMods.length === modules.length) return false;

        const nextState = { ...(primary?.state?.value || base), modules: nextMods };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        if (globalThis.editSelectedItem?.value?.barId === barId && globalThis.editSelectedItem?.value?.moduleId === moduleId) {
            globalThis.selectEditBar?.(barId);
        }
        return true;
    }

    pinApp(barId, appId) {
        const cleanApp = String(appId || '').trim().toLowerCase();
        if (!barId || !cleanApp) return false;
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const pinned = Array.isArray(base.pinned) ? [...base.pinned] : [];
        if (pinned.includes(cleanApp)) return true;
        pinned.push(cleanApp);
        const nextState = { ...(primary?.state?.value || base), pinned };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        if (globalThis.updateDockApps) globalThis.updateDockApps();
        return true;
    }

    unpinApp(barId, appId) {
        const cleanApp = String(appId || '').trim().toLowerCase();
        if (!barId || !cleanApp) return false;
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const pinned = (Array.isArray(base.pinned) ? base.pinned : []).filter(a => String(a).toLowerCase() !== cleanApp);
        const nextState = { ...(primary?.state?.value || base), pinned };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        if (globalThis.updateDockApps) globalThis.updateDockApps();
        return true;
    }

    nudgeAppOrder(barId, appId, delta = 1) {
        if (!barId || !appId) return false;
        const primary = this._panels.get(barId);
        const positions = loadPositions() || {};
        const base = positions[barId] || primary?.state?.value || {};
        const pinned = Array.isArray(base.pinned)
            ? [...base.pinned]
            : (Array.isArray(primary?.state?.value?.pinned) ? [...primary.state.value.pinned] : []);
        const cleanId = String(appId).toLowerCase();
        const idx = pinned.findIndex(x => String(x).toLowerCase() === cleanId);
        if (idx === -1) return false;

        const targetIdx = idx + (delta < 0 ? -1 : 1);
        if (targetIdx < 0 || targetIdx >= pinned.length) return false;

        const tmp = pinned[idx];
        pinned[idx] = pinned[targetIdx];
        pinned[targetIdx] = tmp;

        const nextState = { ...(primary?.state?.value || base), pinned };
        savePositions(barId, nextState);
        this._syncStateInMemory(barId, nextState);
        if (globalThis.updateDockApps) {
            globalThis.updateDockApps();
        }
        return true;
    }

    /**
     * Transfiere una aplicación anclada entre paneles y persiste el cambio.
     * @param {string} appId - Identificador de la aplicación (ej. 'firefox')
     * @param {string} sourcePanelId - ID del panel origen ('dock', 'bar')
     * @param {string} targetPanelId - ID del panel destino ('dock', 'bar')
     * @param {number} [targetIndex=-1] - Posición donde insertar en el destino (-1 = al final)
     * @returns {boolean} true si se transfirió con éxito, false en caso contrario
     */
    transferApp(appId, sourcePanelId, targetPanelId, targetIndex = -1) {
        if (!appId || typeof appId !== 'string') return false;
        if (!sourcePanelId || typeof sourcePanelId !== 'string') return false;
        if (!targetPanelId || typeof targetPanelId !== 'string') return false;

        const positions = loadPositions() || {};

        // Asegurar que sourcePanelId y targetPanelId existan en el estado
        if (!positions[sourcePanelId]) {
            const panel = this._panels.get(sourcePanelId);
            positions[sourcePanelId] = panel?.state?.value ? { ...panel.state.value } : { pinned: [] };
        }
        if (!Array.isArray(positions[sourcePanelId].pinned)) {
            const panel = this._panels.get(sourcePanelId);
            positions[sourcePanelId].pinned = Array.isArray(panel?.state?.value?.pinned)
                ? [...panel.state.value.pinned]
                : [];
        }

        if (!positions[targetPanelId]) {
            const panel = this._panels.get(targetPanelId);
            positions[targetPanelId] = panel?.state?.value ? { ...panel.state.value } : { pinned: [] };
        }
        if (!Array.isArray(positions[targetPanelId].pinned)) {
            const panel = this._panels.get(targetPanelId);
            positions[targetPanelId].pinned = Array.isArray(panel?.state?.value?.pinned)
                ? [...panel.state.value.pinned]
                : [];
        }

        const sourcePinned = [...positions[sourcePanelId].pinned];
        const idx = sourcePinned.indexOf(appId);
        if (idx === -1) {
            return false;
        }

        // Si es el mismo panel, evitar duplicados y mantenerlo en la lista / reordenar
        if (sourcePanelId === targetPanelId) {
            sourcePinned.splice(idx, 1);
            if (typeof targetIndex === 'number' && targetIndex >= 0 && targetIndex <= sourcePinned.length) {
                sourcePinned.splice(targetIndex, 0, appId);
            } else {
                sourcePinned.push(appId);
            }
            positions[sourcePanelId].pinned = sourcePinned;
            savePositions(sourcePanelId, positions[sourcePanelId]);

            for (const p of this.getAll(sourcePanelId)) {
                if (p.state) {
                    p.state.value = { ...p.state.value, pinned: sourcePinned };
                }
                p.apply();
            }
            if (globalThis.updateDockApps) {
                globalThis.updateDockApps();
            }
            return true;
        }

        // Transferencia entre diferentes paneles
        const targetPinned = [...positions[targetPanelId].pinned];
        sourcePinned.splice(idx, 1);
        if (!targetPinned.includes(appId)) {
            if (typeof targetIndex === 'number' && targetIndex >= 0 && targetIndex <= targetPinned.length) {
                targetPinned.splice(targetIndex, 0, appId);
            } else {
                targetPinned.push(appId);
            }
        }

        positions[sourcePanelId].pinned = sourcePinned;
        positions[targetPanelId].pinned = targetPinned;

        const srcMods = normalizeModulesList(positions[sourcePanelId].modules || this._panels.get(sourcePanelId)?.state?.value?.modules, []);
        const dstMods = normalizeModulesList(positions[targetPanelId].modules || this._panels.get(targetPanelId)?.state?.value?.modules, []);
        // El módulo de apps es siempre uno solo ('dockapps'): si la barra destino no lo tiene, se agrega entero.
        if (!dstMods.some(m => m.id === 'dockapps')) {
            dstMods.push({ id: 'dockapps', slot: 'center' });
        }
        // Si la barra origen se queda sin apps ancladas y tiene otros m\u00f3dulos, el m\u00f3dulo de apps se retira solo.
        const cleanSrcMods = (sourcePinned.length === 0 && srcMods.length > 1)
            ? srcMods.filter(m => m.id !== 'dockapps')
            : srcMods;
        positions[sourcePanelId].modules = cleanSrcMods;
        positions[targetPanelId].modules = dstMods;

        savePositions(sourcePanelId, positions[sourcePanelId]);
        savePositions(targetPanelId, positions[targetPanelId]);

        // Actualizar estados reactivos en memoria en todos los monitores
        for (const p of this.getAll(sourcePanelId)) {
            if (p.state) {
                p.state.value = { ...p.state.value, pinned: sourcePinned, modules: cleanSrcMods };
            }
            p.syncModules?.();
            p.apply?.();
        }
        for (const p of this.getAll(targetPanelId)) {
            if (p.state) {
                p.state.value = { ...p.state.value, pinned: targetPinned, modules: dstMods };
            }
            p.syncModules?.();
            p.apply?.();
        }

        if (globalThis.updateDockApps) {
            globalThis.updateDockApps();
        }

        return true;
    }
}

export const registry = new PanelRegistry();
globalThis.panelRegistry = registry;

