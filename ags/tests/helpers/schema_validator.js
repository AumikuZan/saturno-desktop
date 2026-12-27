/**
 * schema_validator.js
 * Authoritative schema validators derived from PROJECT.md Interface Contracts.
 */

/**
 * Validates positions.json structure per PROJECT.md § Saturn State Contract:
 * {
 *   "bar": { "pos": "top"|"bottom"|"left"|"right", "align": "start"|"center"|"end", "fill": bool, "gap": num, "thickness"?: num, "pinned"?: string[] },
 *   "dock": { "pos": ..., ... }
 * }
 */
export function validatePositionsSchema(data) {
    if (!data || typeof data !== 'object') {
        return { valid: false, error: 'positions data must be a non-null object' };
    }

    const validPositions = ['top', 'bottom', 'left', 'right'];
    const validAligns = ['start', 'center', 'end'];

    for (const [panelId, panelConfig] of Object.entries(data)) {
        if (!panelConfig || typeof panelConfig !== 'object') {
            return { valid: false, error: `panel ${panelId} must be an object` };
        }

        if (panelConfig.pos !== undefined) {
            if (!validPositions.includes(panelConfig.pos)) {
                return { valid: false, error: `panel ${panelId}.pos must be one of ${validPositions.join(', ')}, got: ${panelConfig.pos}` };
            }
        }

        if (panelConfig.align !== undefined) {
            if (!validAligns.includes(panelConfig.align)) {
                return { valid: false, error: `panel ${panelId}.align must be one of ${validAligns.join(', ')}, got: ${panelConfig.align}` };
            }
        }

        if (panelConfig.fill !== undefined && typeof panelConfig.fill !== 'boolean') {
            return { valid: false, error: `panel ${panelId}.fill must be boolean, got: ${typeof panelConfig.fill}` };
        }

        if (panelConfig.gap !== undefined && typeof panelConfig.gap !== 'number') {
            return { valid: false, error: `panel ${panelId}.gap must be number, got: ${typeof panelConfig.gap}` };
        }

        if (panelConfig.thickness !== undefined) {
            if (typeof panelConfig.thickness !== 'number' || isNaN(panelConfig.thickness)) {
                return { valid: false, error: `panel ${panelId}.thickness must be a number, got: ${panelConfig.thickness}` };
            }
            if (panelConfig.thickness < 24 || panelConfig.thickness > 120) {
                return { valid: false, error: `panel ${panelId}.thickness must be between 24 and 120, got: ${panelConfig.thickness}` };
            }
        }

        if (panelConfig.pinned !== undefined) {
            if (!Array.isArray(panelConfig.pinned)) {
                return { valid: false, error: `panel ${panelId}.pinned must be an array of strings` };
            }
            for (const item of panelConfig.pinned) {
                if (typeof item !== 'string') {
                    return { valid: false, error: `pinned app item must be string, got: ${typeof item}` };
                }
            }
        }

        if (panelConfig.layout !== undefined) {
            if (!panelConfig.layout || typeof panelConfig.layout !== 'object' || Array.isArray(panelConfig.layout)) {
                return { valid: false, error: `panel ${panelId}.layout must be a non-null object` };
            }
            const requiredZones = ['start', 'center', 'end'];
            for (const zone of requiredZones) {
                if (!Array.isArray(panelConfig.layout[zone])) {
                    return { valid: false, error: `panel ${panelId}.layout.${zone} must be an array of strings` };
                }
                for (const item of panelConfig.layout[zone]) {
                    if (typeof item !== 'string') {
                        return { valid: false, error: `panel ${panelId}.layout.${zone} item must be string, got: ${typeof item}` };
                    }
                }
            }
        }
    }

    return { valid: true };
}

/**
 * Validates normalized notification schema per PROJECT.md § Notification Data Contract:
 * { id: number, summary: string, body: string, urgency: 'low'|'normal'|'critical', actions: Array<{id: string, label: string}>, time: number, timeout: number, dismiss: function, close: function, invoke: function }
 */
export function validateNotificationSchema(obj) {
    if (!obj || typeof obj !== 'object') {
        return { valid: false, error: 'notification must be a non-null object' };
    }

    if (typeof obj.id !== 'number' || isNaN(obj.id)) {
        return { valid: false, error: `notification.id must be a number, got: ${obj.id}` };
    }

    if (typeof obj.summary !== 'string') {
        return { valid: false, error: `notification.summary must be a string, got: ${typeof obj.summary}` };
    }

    if (typeof obj.body !== 'string') {
        return { valid: false, error: `notification.body must be a string, got: ${typeof obj.body}` };
    }

    const validUrgencies = ['low', 'normal', 'critical'];
    if (!validUrgencies.includes(obj.urgency)) {
        return { valid: false, error: `notification.urgency must be one of ${validUrgencies.join(', ')}, got: ${obj.urgency}` };
    }

    if (!Array.isArray(obj.actions)) {
        return { valid: false, error: `notification.actions must be an array, got: ${typeof obj.actions}` };
    }

    if (typeof obj.time !== 'number' || isNaN(obj.time)) {
        return { valid: false, error: `notification.time must be a number, got: ${typeof obj.time}` };
    }

    if (typeof obj.timeout !== 'number' || isNaN(obj.timeout)) {
        return { valid: false, error: `notification.timeout must be a number, got: ${typeof obj.timeout}` };
    }

    if (typeof obj.dismiss !== 'function') {
        return { valid: false, error: `notification.dismiss must be a function, got: ${typeof obj.dismiss}` };
    }

    if (typeof obj.close !== 'function') {
        return { valid: false, error: `notification.close must be a function, got: ${typeof obj.close}` };
    }

    if (typeof obj.invoke !== 'function') {
        return { valid: false, error: `notification.invoke must be a function, got: ${typeof obj.invoke}` };
    }

    return { valid: true };
}

/**
 * Validates Chrome DevTools Protocol / WebKitGTK Remote Inspector schema
 */
export function validateCdpVersionSchema(data) {
    if (!data || typeof data !== 'object') {
        return { valid: false, error: 'CDP version data must be an object' };
    }
    if (!data.Browser && !data['Protocol-Version'] && !data.webSocketDebuggerUrl) {
        return { valid: false, error: 'CDP payload missing standard version fields (Browser, Protocol-Version, or webSocketDebuggerUrl)' };
    }
    return { valid: true };
}
