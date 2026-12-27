const { GLib, Gio, GdkPixbuf } = imports.gi;
import Variable from 'resource:///com/github/Aylur/ags/variable.js';
import * as Utils from 'resource:///com/github/Aylur/ags/utils.js';

const STATE_DIR = `${GLib.get_user_state_dir()}/ags/user`;
const CACHE_DIR = `${GLib.get_user_cache_dir()}/ags/carrier`;
const CARRIER_FILE = `${STATE_DIR}/carrier_items.json`;
const MAX_ITEMS = 30;
const MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024; // 50 MB límite seguro para temporales

const IMAGE_EXTS = new Set(['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp', 'svg', 'avif', 'ico']);
const MIME_TO_EXT = {
    'image/png': 'png',
    'image/jpeg': 'jpg',
    'image/webp': 'webp',
    'image/gif': 'gif',
    'image/svg+xml': 'svg',
    'image/bmp': 'bmp',
    'image/avif': 'avif',
    'video/mp4': 'mp4',
    'video/webm': 'webm',
    'video/quicktime': 'mov',
    'audio/mpeg': 'mp3',
    'audio/ogg': 'ogg',
    'audio/wav': 'wav',
    'audio/flac': 'flac',
    'audio/mp4': 'm4a',
    'application/pdf': 'pdf',
    'application/zip': 'zip',
    'application/gzip': 'gz',
    'application/x-tar': 'tar',
    'application/x-7z-compressed': '7z',
    'application/json': 'json',
};

function _ensureDirs() {
    try { GLib.mkdir_with_parents(STATE_DIR, 0o755); } catch (_) {}
    try { GLib.mkdir_with_parents(CACHE_DIR, 0o755); } catch (_) {}
}

function _formatBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n <= 0) return '';
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function _classifyKind(path, mime = '') {
    const cleanMime = String(mime || '').toLowerCase().split(';')[0].trim();
    const guessed = (!cleanMime && path)
        ? (Gio.content_type_guess(path, null)?.[0] || '').toLowerCase()
        : cleanMime;
    const ext = String(path || '').split('.').pop()?.toLowerCase() || '';

    if (guessed.startsWith('image/') || IMAGE_EXTS.has(ext)) return 'image';
    if (guessed.startsWith('video/') || ['mp4', 'webm', 'mkv', 'mov'].includes(ext)) return 'video';
    if (guessed.startsWith('audio/') || ['mp3', 'ogg', 'wav', 'flac', 'm4a'].includes(ext)) return 'audio';
    if (guessed === 'application/pdf' || ext === 'pdf') return 'pdf';
    if (guessed.includes('zip') || guessed.includes('tar') || guessed.includes('gzip') || guessed.includes('7z') || ['zip', 'tar', 'gz', '7z', 'rar'].includes(ext)) return 'archive';
    return 'file';
}

function _loadItems() {
    try {
        const [ok, bytes] = GLib.file_get_contents(CARRIER_FILE);
        if (ok && bytes) {
            const parsed = JSON.parse(new TextDecoder('utf-8').decode(bytes));
            if (Array.isArray(parsed)) return parsed;
        }
    } catch (_) {}
    return [];
}

function _saveItems(items) {
    _ensureDirs();
    try {
        GLib.file_set_contents(CARRIER_FILE, JSON.stringify(items.slice(0, MAX_ITEMS), null, 2));
    } catch (_) {}
}

export const carrierItems = Variable(_loadItems());

function _commit(next) {
    const trimmed = next.slice(0, MAX_ITEMS);
    carrierItems.value = trimmed;
    _saveItems(trimmed);
}

function _savePixbufAsPng(pixbuf, prefix = 'img') {
    _ensureDirs();
    const dest = `${CACHE_DIR}/${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 5)}.png`;
    pixbuf.savev(dest, 'png', [], []);
    return dest;
}

function _unescapeHtmlAttr(raw) {
    return String(raw || '')
        .replace(/&amp;/g, '&')
        .replace(/&quot;/g, '"')
        .replace(/&#39;/g, "'")
        .replace(/&lt;/g, '<')
        .replace(/&gt;/g, '>')
        .trim();
}

function _pickBestSrcsetUrl(srcset) {
    const entries = String(srcset || '')
        .split(',')
        .map(part => part.trim())
        .filter(Boolean)
        .map(part => {
            const tokens = part.split(/\s+/);
            const url = tokens[0];
            const desc = tokens[1] || '';
            let score = 1;
            const wm = /^(\d+)w$/i.exec(desc);
            const xm = /^([\d.]+)x$/i.exec(desc);
            if (wm) score = Number(wm[1]);
            else if (xm) score = Number(xm[1]) * 1000;
            return { url, score };
        })
        .filter(e => e.url && !e.url.startsWith('blob:'));
    if (entries.length === 0) return null;
    entries.sort((a, b) => b.score - a.score);
    return entries[0].url;
}

function _extractFromHtml(html) {
    const src = String(html || '');
    if (!src) return {};
    const result = { mediaUrl: null, linkUrl: null, linkTitle: null };

    // 1. Video / Audio / Source
    const mediaTag = /<(?:video|audio|source)[^>]+src=["']([^"']+)["']/i.exec(src);
    if (mediaTag?.[1] && !mediaTag[1].startsWith('blob:')) {
        result.mediaUrl = _unescapeHtmlAttr(mediaTag[1]);
    }

    // 2. Imagen (priorizar mayor resolución en srcset, luego src)
    if (!result.mediaUrl) {
        const srcsetMatch = /<img[^>]+srcset=["']([^"']+)["']/i.exec(src);
        const bestSrcset = srcsetMatch?.[1] ? _pickBestSrcsetUrl(_unescapeHtmlAttr(srcsetMatch[1])) : null;
        if (bestSrcset) {
            result.mediaUrl = bestSrcset;
        } else {
            const imgMatch = /<img[^>]+src=["']([^"']+)["']/i.exec(src);
            if (imgMatch?.[1] && !imgMatch[1].startsWith('blob:')) {
                result.mediaUrl = _unescapeHtmlAttr(imgMatch[1]);
            }
        }
    }

    // 3. Enlace con título (<a href="...">Título</a>)
    const aMatch = /<a[^>]+href=["']([^"']+)["'][^>]*>([\s\S]*?)<\/a>/i.exec(src);
    if (aMatch?.[1]) {
        result.linkUrl = _unescapeHtmlAttr(aMatch[1]);
        const plain = aMatch[2].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
        if (plain) result.linkTitle = plain.slice(0, 60);
    }

    return result;
}

function _extractGoogleImgUrl(url) {
    try {
        if (!/google\.[^/]+\/imgres/i.test(url)) return url;
        const m = /[?&]imgurl=([^&]+)/i.exec(url);
        if (m && m[1]) return decodeURIComponent(m[1]);
    } catch (_) {}
    return url;
}

function _originReferer(url) {
    const m = /^(https?:\/\/[^/?#]+)/i.exec(String(url || ''));
    return m ? `${m[1]}/` : '';
}

export function addCarrierImageBytes(bytes, mime = 'image/png', label = 'Imagen del navegador') {
    if (!bytes || bytes.length < 16) return null;
    _ensureDirs();
    const cleanMime = String(mime || 'image/png').toLowerCase().split(';')[0].trim();
    const ext = MIME_TO_EXT[cleanMime] || 'png';
    const tmpDest = `${CACHE_DIR}/drop_${Date.now()}.${ext}`;
    try {
        GLib.file_set_contents(tmpDest, bytes);
        let finalPath = tmpDest;
        let sub = `${ext.toUpperCase()} · ${_formatBytes(bytes.length)}`;
        try {
            const pb = GdkPixbuf.Pixbuf.new_from_file(tmpDest);
            if (pb) {
                sub = `${pb.get_width()} × ${pb.get_height()} px`;
                if (ext !== 'png') {
                    finalPath = _savePixbufAsPng(pb, 'drop');
                    try { GLib.unlink(tmpDest); } catch (_) {}
                }
            }
        } catch (_) {}
        const item = {
            id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            kind: 'image',
            path: finalPath,
            title: label,
            subtitle: sub,
            createdAt: Date.now(),
        };
        _commit([item, ...carrierItems.value]);
        copyCarrierItemToClipboard(item);
        return item;
    } catch (e) {
        print(`[carrier] Error guardando bytes de imagen: ${e}`);
        return null;
    }
}

export function addCarrierDataUrl(dataUrl, label = 'Imagen arrastrada') {
    const m = /^data:image\/([a-zA-Z0-9.+-]+);base64,(.+)$/s.exec(String(dataUrl || '').trim());
    if (!m) return null;
    try {
        const bytes = GLib.base64_decode(m[2].replace(/\s+/g, ''));
        return addCarrierImageBytes(bytes, `image/${m[1]}`, label);
    } catch (e) {
        print(`[carrier] Error guardando data URL: ${e}`);
        return null;
    }
}

export function addCarrierPixbuf(pixbuf, label = 'Imagen capturada') {
    if (!pixbuf) return null;
    try {
        const destPath = _savePixbufAsPng(pixbuf, 'clip');
        const w = pixbuf.get_width?.() || 0;
        const h = pixbuf.get_height?.() || 0;
        const item = {
            id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            kind: 'image',
            path: destPath,
            title: label,
            subtitle: w && h ? `${w} × ${h} px` : 'Imagen PNG',
            createdAt: Date.now(),
        };
        _commit([item, ...carrierItems.value]);
        copyCarrierItemToClipboard(item);
        return item;
    } catch (e) {
        print(`[carrier] Error guardando pixbuf: ${e}`);
        return null;
    }
}

async function _downloadUrlToCarrier(url, fallbackTitle = null) {
    _ensureDirs();
    const cleanUrl = _extractGoogleImgUrl(String(url || '').trim());
    if (!cleanUrl) return null;
    const urlPath = cleanUrl.split(/[?#]/)[0];
    const rawExt = (urlPath.split('.').pop() || '').toLowerCase();
    const tmpFile = `${CACHE_DIR}/tmp_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    const referer = _originReferer(cleanUrl);

    try {
        const curlArgs = [
            'curl', '-sSL', '--max-time', '15',
            '--max-filesize', String(MAX_DOWNLOAD_BYTES),
            '-A', 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
            ...(referer ? ['-e', referer] : []),
            '-o', tmpFile,
            '-w', '%{http_code}|%{content_type}|%{size_download}',
            cleanUrl,
        ];
        const metaOut = await Utils.execAsync(curlArgs).catch(() => '');
        const [codeStr = '', rawCt = '', sizeStr = '0'] = String(metaOut || '').trim().split('|');
        const httpCode = Number(codeStr) || 0;
        const ct = rawCt.toLowerCase().split(';')[0].trim();
        const dlBytes = Number(sizeStr) || 0;

        if (httpCode >= 200 && httpCode < 400 && dlBytes > 0) {
            // 1. Detectar imagen real con GdkPixbuf (incluso si el CDN devuelve octet-stream sin extensión)
            let detectedPb = null;
            try {
                detectedPb = GdkPixbuf.Pixbuf.new_from_file(tmpFile);
            } catch (_) {}

            if (detectedPb || ct.startsWith('image/')) {
                let finalPath = '';
                let ext = 'png';
                if (detectedPb) {
                    finalPath = _savePixbufAsPng(detectedPb, 'img');
                    try { GLib.unlink(tmpFile); } catch (_) {}
                } else {
                    ext = MIME_TO_EXT[ct] || (IMAGE_EXTS.has(rawExt) ? rawExt : 'png');
                    finalPath = `${CACHE_DIR}/img_${Date.now()}.${ext}`;
                    Gio.File.new_for_path(tmpFile).move(Gio.File.new_for_path(finalPath), Gio.FileCopyFlags.OVERWRITE, null, null);
                }
                const rawBase = GLib.path_get_basename(urlPath) || '';
                const baseName = (rawBase && rawBase !== 'images' && rawBase.includes('.'))
                    ? rawBase.replace(/\.[^.]+$/, `.${ext}`)
                    : (fallbackTitle || `imagen.${ext}`);
                const sub = detectedPb
                    ? `${detectedPb.get_width()} × ${detectedPb.get_height()} px`
                    : `${ext.toUpperCase()} · ${_formatBytes(dlBytes)}`;
                const item = {
                    id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                    kind: 'image',
                    path: finalPath,
                    title: baseName.slice(0, 60),
                    subtitle: sub,
                    createdAt: Date.now(),
                };
                _commit([item, ...carrierItems.value.filter(x => x.path !== finalPath)]);
                copyCarrierItemToClipboard(item);
                return item;
            }

            // 2. Detectar otros archivos descargables (video, audio, PDF, ZIP/archivos, octet-stream)
            const isWebPage = ct === '' || ct === 'text/html' || ct === 'application/xhtml+xml' || ct.startsWith('text/plain');
            if (!isWebPage) {
                const ext = MIME_TO_EXT[ct] || (rawExt && rawExt.length <= 6 && /^[a-z0-9]+$/.test(rawExt) ? rawExt : 'bin');
                const finalPath = `${CACHE_DIR}/file_${Date.now()}.${ext}`;
                Gio.File.new_for_path(tmpFile).move(Gio.File.new_for_path(finalPath), Gio.FileCopyFlags.OVERWRITE, null, null);
                const rawBase = GLib.path_get_basename(urlPath) || '';
                const baseName = (rawBase && rawBase.includes('.')) ? rawBase : (fallbackTitle || `archivo.${ext}`);
                const kind = _classifyKind(finalPath, ct);
                const item = {
                    id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                    kind,
                    path: finalPath,
                    title: baseName.slice(0, 60),
                    subtitle: _formatBytes(dlBytes) || ct,
                    createdAt: Date.now(),
                };
                _commit([item, ...carrierItems.value.filter(x => x.path !== finalPath)]);
                copyCarrierItemToClipboard(item);
                return item;
            }
        }
    } catch (e) {
        print(`[carrier] Error descargando URL: ${e}`);
    }

    try { GLib.unlink(tmpFile); } catch (_) {}
    return addCarrierText(cleanUrl, fallbackTitle);
}

export function addCarrierUri(rawUri, fallbackTitle = null) {
    if (!rawUri) return null;
    let path = String(rawUri).trim();
    if (!path) return null;

    if (path.startsWith('data:image/')) {
        return addCarrierDataUrl(path, fallbackTitle || 'Imagen arrastrada');
    }
    if (/^https?:\/\//i.test(path)) {
        _downloadUrlToCarrier(path, fallbackTitle).catch(print);
        return true;
    }
    if (path.startsWith('file://')) {
        try {
            const localPath = Gio.File.new_for_uri(path).get_path();
            if (localPath) path = localPath;
        } catch (_) {
            path = decodeURIComponent(path.replace(/^file:\/\//, ''));
        }
    }

    const basename = GLib.path_get_basename(path) || path;
    let sizeText = '';
    let isDir = false;
    try {
        const info = Gio.File.new_for_path(path).query_info('standard::size,standard::type', Gio.FileQueryInfoFlags.NONE, null);
        if (info) {
            isDir = info.get_file_type() === Gio.FileType.DIRECTORY;
            if (!isDir) sizeText = _formatBytes(info.get_size());
        }
    } catch (_) {}

    const kind = isDir ? 'file' : _classifyKind(path);
    const item = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        kind,
        path,
        title: basename,
        subtitle: isDir ? 'Carpeta' : (sizeText || path),
        createdAt: Date.now(),
    };

    _commit([item, ...carrierItems.value.filter(x => x.path !== path)]);
    copyCarrierItemToClipboard(item);
    return item;
}

export function addCarrierText(rawText, customTitle = null) {
    const text = String(rawText || '').trim();
    if (!text) return null;
    const isUrl = /^https?:\/\/\S+$/i.test(text);
    const firstLine = text.split('\n')[0].trim();
    const item = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        kind: isUrl ? 'link' : 'text',
        text,
        title: (customTitle || firstLine || 'Texto').slice(0, 60),
        subtitle: isUrl ? text.replace(/^https?:\/\//i, '').slice(0, 42) : `${text.length} caracteres`,
        createdAt: Date.now(),
    };
    _commit([item, ...carrierItems.value.filter(x => x.text !== text)]);
    copyCarrierItemToClipboard(item);
    return item;
}

/**
 * Punto de entrada único (agnóstico al navegador) para procesar cualquier drop o pegado.
 * Combina bytes de imagen, DOM HTML (srcset/img/video/audio/a), URIs y texto plano.
 */
export function ingestCarrierPayload({ imageBytes = null, imageMime = '', pixbuf = null, html = '', uris = [], text = '' } = {}) {
    // 1. Bytes directos de imagen entregados por el origen (canvas, sitios con login, blob:)
    if (imageBytes && imageBytes.length > 32) {
        if (addCarrierImageBytes(imageBytes, imageMime || 'image/png')) return true;
    }
    if (pixbuf) {
        if (addCarrierPixbuf(pixbuf)) return true;
    }

    // 2. Extraer media (img/srcset/video/audio) y título de enlace desde el DOM HTML si existe
    const parsed = _extractFromHtml(html);
    if (parsed.mediaUrl) {
        if (addCarrierUri(parsed.mediaUrl, parsed.linkTitle)) return true;
    }

    // 3. Procesar URIs (archivos locales de Dolphin o URLs web/descargables)
    const cleanUris = (Array.isArray(uris) ? uris : []).map(u => String(u || '').trim()).filter(Boolean);
    if (cleanUris.length > 0) {
        let anyOk = false;
        for (const u of cleanUris) {
            if (addCarrierUri(u, parsed.linkTitle)) anyOk = true;
        }
        if (anyOk) return true;
    }

    // 4. Enlace extraído del HTML si no hubo URIs
    if (parsed.linkUrl) {
        if (addCarrierUri(parsed.linkUrl, parsed.linkTitle)) return true;
    }

    // 5. Texto plano (si es URL o data URI se resuelve universalmente, si no se guarda como texto)
    const cleanText = String(text || '').trim();
    if (cleanText) {
        const inlineHtml = _extractFromHtml(cleanText);
        if (inlineHtml.mediaUrl) return Boolean(addCarrierUri(inlineHtml.mediaUrl, inlineHtml.linkTitle));
        if (/^(https?:\/\/|data:image\/|file:\/\/)/i.test(cleanText)) {
            return Boolean(addCarrierUri(cleanText, parsed.linkTitle));
        }
        return Boolean(addCarrierText(cleanText));
    }
    return false;
}

export function removeCarrierItem(id) {
    _commit(carrierItems.value.filter(x => x.id !== id));
}

export function clearCarrierItems() {
    _commit([]);
}

export function copyCarrierItemToClipboard(item) {
    if (!item) return;
    if (item.kind === 'image' && item.path) {
        const ext = String(item.path).split('.').pop()?.toLowerCase() || 'png';
        const mime = {
            png: 'image/png',
            jpg: 'image/jpeg',
            jpeg: 'image/jpeg',
            webp: 'image/webp',
            gif: 'image/gif',
            svg: 'image/svg+xml',
        }[ext] || 'image/png';
        const safe = item.path.replace(/'/g, "'\\''");
        Utils.execAsync(['sh', '-c', `wl-copy --type ${mime} < '${safe}'`]).catch(print);
    } else if (item.path) {
        const uri = Gio.File.new_for_path(item.path).get_uri();
        Utils.execAsync(['sh', '-c', `printf '%s\\n' '${uri.replace(/'/g, "'\\''")}' | wl-copy --type text/uri-list`])
            .catch(() => Utils.execAsync(['wl-copy', item.path]).catch(print));
    } else if (item.text) {
        Utils.execAsync(['wl-copy', item.text]).catch(print);
    }
}

export async function pasteFromSystemClipboard() {
    try {
        const typesOut = await Utils.execAsync(['wl-paste', '--list-types']).catch(() => '');
        const types = String(typesOut || '').split('\n').map(s => s.trim());

        if (types.some(t => t === 'text/uri-list')) {
            const uriOut = await Utils.execAsync(['wl-paste', '--type', 'text/uri-list']).catch(() => '');
            const uris = String(uriOut || '').split(/\r?\n/).filter(l => l && !l.startsWith('#'));
            if (uris.length > 0) return ingestCarrierPayload({ uris });
        }
        if (types.some(t => t.startsWith('image/'))) {
            _ensureDirs();
            const dest = `${CACHE_DIR}/clip_${Date.now()}.png`;
            const safe = dest.replace(/'/g, "'\\''");
            await Utils.execAsync(['sh', '-c', `wl-paste --type image/png > '${safe}'`]);
            try {
                const pb = GdkPixbuf.Pixbuf.new_from_file(dest);
                if (pb) {
                    const item = {
                        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                        kind: 'image',
                        path: dest,
                        title: 'Imagen del portapapeles',
                        subtitle: `${pb.get_width()} × ${pb.get_height()} px`,
                        createdAt: Date.now(),
                    };
                    _commit([item, ...carrierItems.value]);
                    return true;
                }
            } catch (_) {}
        }
        const html = types.includes('text/html')
            ? await Utils.execAsync(['wl-paste', '--type', 'text/html']).catch(() => '')
            : '';
        const text = await Utils.execAsync(['wl-paste', '--no-newline']).catch(() => '');
        return ingestCarrierPayload({ html, text });
    } catch (e) {
        print(`[carrier] Error pegando portapapeles: ${e}`);
    }
    return false;
}
