/**
 * Updating and resetting the app shell (#151).
 *
 * Update app replaces the offline copy only once a complete new copy is cached, and leaves it untouched when the
 * server cannot be reached, so pressing it on a plane keeps the app working offline. Reset app is the full wipe, kept
 * for real breakage: it asks first and refuses while the server cannot be reached, because a wiped app cannot start
 * again until the server answers.
 */
import { CORE_UI_SCRIPTS, purgeSutramCaches, ensureAppShellCached, getBackendAdapter, reportSutramBuildBooted } from '/static/extensions/system/insetu_sdk.js';
import { collectOfflineBootModuleUrls } from '/static/extensions/system/manifest_sync.js';

export const REFETCH_TIMEOUT_MS = 15000;

export const SERVER_PROBE_URL = '/auth/bootstrap';
export const SERVER_PROBE_TIMEOUT_MS = 4000;
const _bootModuleUrls = () => collectOfflineBootModuleUrls(CORE_UI_SCRIPTS);
const _notify = (msg, ms = 10000) => window.inSetu?.ui?.setGlobalStatus?.(msg, ms);

/** Whether insetu's own server answers right now. The browser's online flag is not asked: plane and hotel wifi report
 * online while nothing gets through. A captive portal answers with its own page, so only the bootstrap route's own JSON
 * answer counts (an object with 'status' or 'error'); a gateway error (502, 503, 504, 511) means a proxy answered, not
 * insetu. Any other status counts, so a server whose bootstrap errors can still be reset. The service worker never
 * serves this path from cache. */
export async function probeServer({ fetchImpl = (...args) => fetch(...args), timeoutMs = SERVER_PROBE_TIMEOUT_MS } = {}) {
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const probeTimer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
    try {
        const res = await fetchImpl(`${SERVER_PROBE_URL}?probe=${Date.now()}`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
            cache: 'no-store', credentials: 'same-origin', signal: ctrl?.signal,
        });
        if (!res || res.redirected || [502, 503, 504, 511].includes(res.status)) return false;
        if (!String(res.headers?.get?.('Content-Type') || '').includes('application/json')) return false;
        const body = await res.json();
        return Boolean(body && typeof body === 'object' && ('status' in body || 'error' in body));
    } catch (_) {
        return false;
    } finally {
        if (probeTimer) clearTimeout(probeTimer);
    }
}

function _reloadFresh() {
    const url = new URL(window.location.href);
    url.searchParams.set('_refresh', String(Date.now()));
    window.location.replace(url.toString());
}

/** Drops legacy UI state keys and the event stream, just before a reload that is certain. */
function _prepareForReload() {
    window.inSetu?.sse?.disconnect?.();
    try {
        Object.keys(localStorage).forEach(k => {
            if (k.startsWith('insetu_task_') || k.startsWith('insetu_lib_')) localStorage.removeItem(k);
        });
    } catch (_) {}
}

/** Asks the browser's HTTP cache for fresh copies of the boot modules (the service worker's cache is already fresh).
 * Bounded: a hung request must not hold up a reload that is already certain. */
async function _refetchModules(urls) {
    const adapter = getBackendAdapter();
    const all = Promise.allSettled((urls || []).map(u => (
        adapter ? adapter.fetchRaw(u, { cache: 'reload', credentials: 'same-origin' }) : fetch(u, { cache: 'reload', credentials: 'same-origin' })
    )));
    let refetchTimer = null;
    try {
        await Promise.race([all, new Promise(resolve => { refetchTimer = setTimeout(resolve, REFETCH_TIMEOUT_MS); })]);
    } finally {
        clearTimeout(refetchTimer);
    }
}

/** The new version's own module list, read from the server's current page. The running page only knows the old
 * version's modules, so a module new in this version would otherwise be missing from the new offline copy, and the
 * app could not start offline once that copy replaced the old one. Null when the page cannot be read. */
export async function fetchNewModuleAssets({ fetchImpl = (...args) => fetch(...args) } = {}) {
    try {
        const res = await fetchImpl(`/?assets=${Date.now()}`, { cache: 'no-store', credentials: 'same-origin', headers: { 'X-Sutram-Revalidate': '1' } });
        return res?.ok ? parseModuleAssets(await res.text()) : null;
    } catch (_) {
        return null;
    }
}

/** The INSETU_MODULE_ASSETS map in a page's HTML, or null. */
export function parseModuleAssets(html) {
    try {
        const match = String(html || '').match(/window\.INSETU_MODULE_ASSETS\s*=\s*(\{.*\});\s*$/m);
        const map = match ? JSON.parse(match[1]) : null;
        return map && typeof map === 'object' && !Array.isArray(map) ? map : null;
    } catch (_) {
        return null;
    }
}

/** sutram's assetsFromShell hook: the boot modules the new page lists, so a new build's offline copy holds its own
 * modules rather than the running page's guesses. */
export function moduleAssetsFromShell(html) {
    const map = parseModuleAssets(html);
    return map ? collectOfflineBootModuleUrls(CORE_UI_SCRIPTS, map) : [];
}

/** Tells the service worker this build started, which retires the previous build it kept as a fallback (sutram keeps
 * a newly promoted build on probation until a page of it reports a boot). */
export function reportBootedBuild() {
    return reportSutramBuildBooted({ buildId: window.INSETU_BUILD_ID || getBackendAdapter()?.getBuildId?.() || null });
}
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    if (window.BOOT_COMPLETE) reportBootedBuild();
    else window.addEventListener('insetu:boot-complete', reportBootedBuild, { once: true });
}

/**
 * Update app: probe the server, build the complete new app shell beside the current one, and reload only once it is
 * complete. The current offline copy stays whenever the server cannot be reached or the download does not finish.
 */
export async function updateApp({
    probe = probeServer, buildShell = ensureAppShellCached, collectAssets = _bootModuleUrls,
    newAssets = fetchNewModuleAssets, refetch = _refetchModules, reload = _reloadFresh, notify = _notify,
} = {}) {
    notify('Checking the server before updating...', 4000);
    if (!(await probe())) {
        notify("Can't reach the inSetu server, so nothing was updated. Your offline copy is unchanged. On hotel or plane wifi, sign in to the wifi first.");
        return { status: 'unreachable' };
    }
    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
        // sutram builds nothing while the browser reports offline, even with a local server answering.
        notify('The server answers, but this browser reports no network, so nothing was updated. Your offline copy is unchanged.');
        return { status: 'browser_offline' };
    }
    const assetMap = await newAssets();
    if (!assetMap) {
        notify("Couldn't read the current version's page (the server may be in recovery mode), so nothing was updated. Your offline copy is unchanged.");
        return { status: 'incomplete' };
    }
    const assets = () => Array.from(new Set([...collectAssets(), ...collectOfflineBootModuleUrls(CORE_UI_SCRIPTS, assetMap)]));
    notify('Downloading the current version...', 30000);
    let result = null;
    try {
        result = await buildShell({
            force: true,
            buildId: window.INSETU_BUILD_ID || getBackendAdapter()?.getBuildId?.() || null,
            buildIdHeader: 'X-InSetu-Build-ID',
            staticPathPrefix: '/static/',
            excludePathPrefix: '/api/',
            additionalAssets: assets,
            assetsFromShell: moduleAssetsFromShell,
        });
    } catch (_) {
        result = null;
    }
    if (!result?.complete) {
        // A file the old version had and the new one dropped also fails the download, and retrying can't fix that:
        // Reset app is the way through (sutram counting a 404 as "not in this build" is the real fix).
        notify("The update didn't finish downloading, so the current version stays. Try again on a steadier connection; if it keeps failing while online, use Reset app.");
        return { status: 'incomplete' };
    }
    _prepareForReload();
    await refetch(assets());
    reload();
    return { status: 'updated', buildId: result.buildId || null };
}

async function _confirmReset() {
    const message = 'Reset app deletes the offline copy and every cached file, unregisters the service worker and reloads. '
        + 'Edits waiting to sync are kept. Use it only when the app is broken; Update app is the safe refresh.';
    const ui = window.inSetu?.ui;
    if (ui?.confirmModal) return Boolean(await ui.confirmModal({ title: 'Reset app', message, confirmLabel: 'Reset', intent: 'danger' }));
    return confirm(message);
}

/** The full wipe: every cache and service worker registration. */
async function _wipeShell() {
    await purgeSutramCaches({ forceWhenOffline: true });  // forced: the probe has just shown the server answers
    if (typeof caches !== 'undefined' && caches.keys) {
        const names = await caches.keys();
        await Promise.all(names.map(name => caches.delete(name)));
    }
    if (navigator.serviceWorker?.getRegistrations) {
        const regs = await navigator.serviceWorker.getRegistrations();
        await Promise.all(regs.map(r => r.unregister()));
    }
}

/** Reset app: asks first, then wipes only while the server answers, so the app can start again straight after. */
export async function resetApp({
    probe = probeServer, confirmFn = _confirmReset, wipe = _wipeShell, collectAssets = _bootModuleUrls,
    refetch = _refetchModules, reload = _reloadFresh, notify = _notify,
} = {}) {
    if (!(await confirmFn())) return { status: 'cancelled' };
    if (!(await probe())) {
        notify("Can't reach the inSetu server, so the app was not reset: it could not start again until the server answers.");
        return { status: 'unreachable' };
    }
    _prepareForReload();
    try {
        await wipe();
        await refetch(collectAssets());
    } finally {
        reload();  // the server answers, so a fresh start works even if part of the wipe failed
    }
    return { status: 'reset' };
}

/** The gear menu's System entries: the safe update, and the guarded wipe for when the app is broken. */
export function appShellMenuItems() {
    return [
        { id: 'sys:refresh', label: 'Update app', icon: 'refresh-cw', intent: 'highlight', onClick: () => updateApp() },
        { id: 'sys:reset', label: 'Reset app', icon: 'trash-2', intent: 'danger', onClick: () => resetApp() },
    ];
}
