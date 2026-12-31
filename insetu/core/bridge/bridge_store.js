/**
 * Yomama Sync Bridge state store (BridgeStore) and declarative gate/flag UI metadata maps.
 */
import { createExtensionStore } from '/static/extensions/system/insetu_sdk.js';

window.inSetu = window.inSetu || { stores: {}, extensions: {}, ui: {} };

const EXAMPLES_BEGIN_MARKER = '<!-- yomama:examples -->';
const EXAMPLES_END_MARKER = '<!-- /yomama:examples -->';
// Parallel logic: tests/parity/patch_block_splitting.json
/**
 * Blanks the patch protocol's own examples (between its example markers), keeping line numbers, so a pasted context
 * pack that carries the protocol never stages them. Markers count only as whole lines. Mirrors
 * parser.blank_example_regions on the server.
 */
export function blankExampleRegions(text) {
    if (!text || !text.includes(EXAMPLES_BEGIN_MARKER)) return text;
    // A marker counts only as a whole line, as the protocol writes it; one quoted inside a line is ordinary text.
    const lines = text.split('\n');
    const isMarker = (line, marker) => line.trim() === marker;
    let inside = false;
    return lines.map((line) => {
        if (!inside && isMarker(line, EXAMPLES_BEGIN_MARKER)) { inside = true; return ''; }
        if (inside) {
            if (isMarker(line, EXAMPLES_END_MARKER)) inside = false;
            return '';
        }
        return line;
    }).join('\n');
}

export const BRIDGE_BASE_LAYOUT_SLOTS = [
    {
        slot: "slots:sub-navigation",
        targetParent: "edit",
        id: "bridge",
        label: "Yomama",
        icon: "bridge",
        intent: "highlight",
        order: 1,
        component: "insetu-ext-bridge"
    },
    { slot: "slots:yomama-surface", id: "bridge", label: "Bridge", icon: "bridge", intent: "highlight", order: 10, component: null },
    { slot: "slots:yomama-surface", id: "receipts", label: "Receipts", icon: "history", intent: "success", order: 40, component: "insetu-ext-bridge-history" }
];

export const BRIDGE_GATE_UI_MAP = {
    DESTRUCTIVE_DELETE: { label: 'Confirm Delete', intent: 'danger', icon: 'trash-2' },
    OVERWRITE_EXISTING: { label: 'Confirm Overwrite', intent: 'warning', icon: 'file-warning' },
    EXPANSION_RISK: { label: 'Confirm Expansion', intent: 'warning', icon: 'maximize-2' },
    SYNTAX_ERROR: { label: 'Ignore Syntax & Apply', intent: 'danger', icon: 'alert-triangle' },
    OUT_OF_SCOPE_TARGET: { label: 'Authorize File Edit', intent: 'warning', icon: 'shield-alert' }
};

export const BRIDGE_FLAG_UI_MAP = {
    ast_relocate: {
        label: (p) => {
            const rawDst = p.target_uri && window.inSetu?.utils?.InSetuURI ? new window.inSetu.utils.InSetuURI(p.target_uri).basename : '';
            const dstName = window.inSetu?.utils?.truncateFilename ? window.inSetu.utils.truncateFilename(rawDst, 18) : rawDst;
            return dstName ? `relocate → ${dstName}` : 'relocate';
        },
        tooltip: (p) => `relocate:${p.symbol || ''}${p.target_uri ? ` → ${p.target_uri}` : ''}`,
        intent: 'highlight'
    },
    ast_rename: {
        label: (p) => `renamed (${p.renamed_count || 0})`,
        tooltip: (p) => `Renamed ${p.symbol || ''} in ${p.renamed_count || 0} file(s)`,
        intent: 'highlight'
    },
    skipped_unpinned: {
        label: (p) => `skipped ${(p.skipped_unpinned || []).length} not pinned`,
        tooltip: (p) => `Not renamed (repository not pinned): ${(p.skipped_unpinned || []).join(', ')}`,
        intent: 'warning'
    },
    skipped_held: {
        label: (p) => `skipped ${(p.skipped_held || []).length} with a stored key`,
        tooltip: (p) => `Not renamed (the file holds a stored key): ${(p.skipped_held || []).join(', ')}`,
        intent: 'warning'
    },
    not_confirmed: {
        label: () => 'not confirmed',
        tooltip: () => "Sent, but akasa didn't confirm the write in time: it may have landed or may still land. Not in the ledger, so Undo won't cover it.",
        intent: 'warning'
    },
    not_written: {
        label: () => 'not written',
        tooltip: () => 'The patch matched, but its change was refused or failed. Its text has nothing to repair.',
        intent: 'danger'
    },
    move_file: {
        label: (p) => {
            const rawDst = p.target_uri && window.inSetu?.utils?.InSetuURI ? new window.inSetu.utils.InSetuURI(p.target_uri).basename : (p.target_uri || '');
            const dstName = window.inSetu?.utils?.truncateFilename ? window.inSetu.utils.truncateFilename(rawDst, 18) : rawDst;
            return `move → ${dstName}`;
        },
        tooltip: (p) => `move → ${p.target_uri || ''}`,
        intent: 'highlight'
    },
    archive_file: {
        label: () => 'archived',
        tooltip: (p) => `archive → ${p.target_uri || 'archived'}`,
        intent: 'highlight'
    },
    delete_file: { label: () => 'delete file', intent: 'danger' },
    confirm_delete: { label: () => 'confirm delete', intent: 'danger' },
    json_patch: { label: () => 'json patch', intent: 'primary' },
    already_applied: { label: () => 'Already Applied', intent: 'success' },
    rebased_overlap: { label: () => 'Rebased Overlap', intent: 'success' },
    sandwich_healed: { label: () => '✨ Sandwich Auto-Healed', intent: 'success' },
    code_removal: { label: () => 'Code Removal', intent: 'warning' },
    expansion_risk: { label: () => 'Expansion Risk', intent: 'warning' },
    'confirm-to-overwrite': { label: () => 'Confirm Overwrite', intent: 'warning' },
    ambiguous_anchor: { label: () => 'Ambiguous Anchor', intent: 'warning' },
    protected_needs_confirmation: { label: () => 'Protected: Waits for Your Confirmation', intent: 'warning' },
    read_only_mount: { label: () => 'Read-Only Mount', intent: 'danger' },
    banned_target: { label: () => 'Banned Target', intent: 'danger' },
    already_there: { label: () => 'Already in the Target', intent: 'danger' },
    execution_locked: { label: () => 'Execution Locked', intent: 'danger' }
};

/** The line where a cell's directive names its own file, as [its index, the match], or null when it leaves that to the
 *  block's FILE header. By the parser's rules (parser.py, _flush_directive_block): keys in any case, the last of a
 *  repeated key; MOVE takes FROM then FILE, ARCHIVE and DELETE FILE then FROM, RELOCATE FROM, RENAME SCOPE; a key with no
 *  value counts as unwritten. */
const ownFileLine = (lines) => {
    const open = /^[ \t]*(?:<[ \t]*){3,}(COMMENT|RELOCATE|RENAME|MOVE_FILE|ARCHIVE_FILE|DELETE_FILE|TEXTEDIT|JSON_PATCH|SEARCH(?:\s+REGEX)?)\b[ \t]*\r?$/;
    const at = lines.findIndex(l => open.test(l) && l.match(open)[1] !== 'COMMENT');  // the cell's own block, as the parser marks it
    const kind = at < 0 ? '' : lines[at].match(open)[1];
    const keys = { MOVE_FILE: ['FROM', 'FILE'], ARCHIVE_FILE: ['FILE', 'FROM'], DELETE_FILE: ['FILE', 'FROM'], RELOCATE: ['FROM'], RENAME: ['SCOPE'] }[kind] || [];
    const body = (i) => i > at && !lines.slice(at + 1, i + 1).some(l => /^[ \t]*(?:>[ \t]*){1,}(?:REPLACE|EXECUTE)[ \t]*\r?$/.test(l));
    for (const key of keys) {
        const re = new RegExp(`^([ \\t]*${key}[ \\t]*:[ \\t]*)([^\\r]*)(\\r?)$`, 'i');
        const i = lines.findLastIndex((l, n) => body(n) && re.test(l));
        if (i >= 0 && lines[i].match(re)[2].trim()) return [i, lines[i].match(re)];
    }
    return null;
};

/** A path as a URI. One with a scheme stays as written: a RENAME's SCOPE can be a bare vfs://, and the bridge judges the rest. */
const asUri = (path) => (path.includes('://') || !window.inSetu?.vfs?.normalizeVfsURI ? path : window.inSetu.vfs.normalizeVfsURI(path));

/** The file a block changes: the one its directive names, else its FILE header's. */
const blockFile = (content, header) => {
    const own = ownFileLine((content || '').split('\n'))?.[1][2].trim();
    return own ? asUri(own) : header;
};

/** Whether a block names its file itself, whatever its FILE header says. */
export const namesItsFile = (content) => ownFileLine((content || '').split('\n')) !== null;

/** A cell as it is sent. A block that names its file itself gets no FILE header: a RENAME over everything has no file to put there. */
export const cellText = (cell) => `${namesItsFile(cell.content) ? '' : `<<<<<<< FILE: ${cell.file}\n`}<<<<<<< ID: ${cell.id}\n${cell.content}`;

/** The cell with its block pointed at another file, where the patch wrote it: the directive's own line, else the FILE header. */
const pointedAt = (cell, file) => {
    const lines = (cell.content || '').split('\n');
    const own = ownFileLine(lines);
    if (!own) return { ...cell, file };
    const [i, [, head, , cr]] = own;
    lines[i] = head + file + cr;
    return { ...cell, file, content: lines.join('\n') };
};

/** Whether new patch text can help a failed patch: the bridge says so where the failure is made, and every repair button goes by it. */
export const needsNewText = (patch) => patch?.new_text_helps === true;

/** The files a transaction changed; if it changed none, the ones its patches name (a scope over every repository names none). */
export const touchedFiles = (telemetry) => {
    const patches = telemetry?.patches || [];
    const changed = patches.flatMap(p => p.changed_files || []);
    return changed.length > 0 ? [...new Set(changed)] : patches.map(p => p.resolved_file || p.original_file).filter(f => /^vfs:\/\/[^/*?[]+(\/|$)/.test(f || ''));
};

export const BridgeStore = createExtensionStore('Bridge', {
    cells: [],
    sourceSessionId: null,
    resolutions: {},
    activeSurface: 'bridge',
    repairMode: 'algorithmic',
    autoHeal: false,
    fastTierStatus: {
        canAutoHeal: false,
        reason: 'Checking Fast LLM tier configuration...',
        model: '',
        endpointId: '',
        isWebChat: false
    },
    drawerOpen: false,
    drawerCollapsedDesktop: false,
    activeBridgeJobId: null,
    viewMode: 'input',
    consoleOutput: 'Ready...',
    telemetry: null,
    historyRecords: [],
    historyViewMode: 'transaction',
    editCellId: null,
    editCellOriginalFile: '',
    setRepairMode: (mode) => {
        const clean = ['off', 'algorithmic', 'ai_assisted'].includes(mode) ? mode : 'algorithmic';
        const canAi = Boolean(BridgeStore.getState().fastTierStatus?.canAutoHeal);
        const finalMode = (clean === 'ai_assisted' && !canAi) ? 'algorithmic' : clean;
        BridgeStore.setState({
            repairMode: finalMode,
            autoHeal: finalMode === 'ai_assisted'
        });
    },
    cycleRepairMode: () => {
        const st = BridgeStore.getState();
        const cur = st.repairMode || 'algorithmic';
        const canAi = Boolean(st.fastTierStatus?.canAutoHeal);
        const order = canAi ? ['off', 'algorithmic', 'ai_assisted'] : ['off', 'algorithmic'];
        const nextIdx = (order.indexOf(cur) + 1) % order.length;
        BridgeStore.getState().setRepairMode(order[nextIdx]);
    },
    setResolution: (key, patch) => {
        if (!key) return;
        BridgeStore.setState(state => ({
            resolutions: {
                ...(state.resolutions || {}),
                [key]: { ...((state.resolutions || {})[key] || {}), ...patch }
            }
        }));
    },
    setActiveSurface: (surface) => {
        const target = surface || 'bridge';
        BridgeStore.setState({ activeSurface: target, drawerOpen: false });
        const slots = window.ExtensionRegistry?.getLayoutSlots?.() || [];
        const matched = slots.find(s => s.slot === 'slots:yomama-surface' && ((s.rawId || s.id.split(':').pop()) === target || s.id === target));
        const nextIntent = matched?.intent || (target === 'receipts' ? 'success' : 'highlight');
        const nextIcon = matched?.icon || 'bridge';
        if (window.ExtensionRegistry?.setDynamicLayoutSlots) {
            window.ExtensionRegistry.setDynamicLayoutSlots(
                'bridge',
                BRIDGE_BASE_LAYOUT_SLOTS.map((slot, idx) => idx === 0 ? { ...slot, icon: nextIcon, intent: nextIntent } : { ...slot })
            );
        }
    },
    toggleDrawer: () => {
        BridgeStore.setState(s => ({
            drawerOpen: !s.drawerOpen,
            drawerCollapsedDesktop: !s.drawerCollapsedDesktop
        }));
    },
    parseAndAppendCells: (text, options = {}) => {
        const stayOnCurrentSurface = Boolean(options?.stayOnCurrentSurface);
        const incomingSessionId = options?.sourceSessionId || null;
        const normalized = (text || '').replace(/\u00A0/g, ' ').replace(/\r\n/g, '\n');
        const val = blankExampleRegions(normalized);
        if (val !== normalized && window.inSetu?.ui?.setGlobalStatus) {
            window.inSetu.ui.setGlobalStatus("Skipped the patch protocol's own examples.", 3000);
        }
        const lines = val.split('\n');
        const newCells = [];
        let cellIdx = 0;

        let currentFile = null;
        let pendingCellId = null;
        let isInsideChunk = false;
        let chunkLines = [];
        let chunkKind = '';
        let fileRawLines = [];
        let foundChunksInFile = false;

        const takeId = () => {  // two patches in one text can each number their blocks from zero
            const id = pendingCellId;
            pendingCellId = null;
            return id && !newCells.some(c => c.id === id) ? id : `cell_${Date.now()}_${cellIdx++}`;
        };

        const flushFileFallback = () => {
            if (currentFile && !foundChunksInFile && fileRawLines.length > 0) {
                const content = fileRawLines.join('\n').trim();
                if (content) newCells.push({ id: takeId(), file: currentFile, content, active: true });
            }
        };

        for (let i = 0; i < lines.length; i++) {
            const line = lines[i];
            const trimmed = line.trim();
            if (line.startsWith('<<<<<<< FILE:')) {
                flushFileFallback();
                const rawTarget = line.substring(13).trim();
                currentFile = window.inSetu?.vfs?.normalizeVfsURI ? window.inSetu.vfs.normalizeVfsURI(rawTarget) : (rawTarget.includes('://') ? rawTarget : `vfs://${rawTarget.replace(/^\/+/, '')}`);
                pendingCellId = null;
                isInsideChunk = false;
                chunkLines = [];
                fileRawLines = [];
                foundChunksInFile = false;
                continue;
            }
            if (trimmed.startsWith('<<<<<<< ID:') && !isInsideChunk) {
                pendingCellId = trimmed.substring(11).trim() || null;
                continue;
            }
            if (currentFile && !isInsideChunk) {
                fileRawLines.push(line);
                // An edit that lost its SEARCH line, by the parser's rule: a REPLACE closes it before anything else opens.
                if (trimmed === '=======' && /^[>\s]+REPLACE/.test(lines.slice(i + 1).find(l => /^\s*([<>])(\s*\1){2}/.test(l)) || '')) {
                    isInsideChunk = true;
                    chunkKind = '<<<<<<< SEARCH';
                    chunkLines = [line];
                    continue;
                }
            }
            if (
                trimmed === '<<<<<<< COMMENT' ||
                trimmed === '<<<<<<< SEARCH' ||
                trimmed === '<<<<<<< SEARCH REGEX' ||
                trimmed === '<<<<<<< TEXTEDIT' ||
                trimmed === '<<<<<<< JSON_PATCH' ||
                trimmed === '<<<<<<< RELOCATE' ||
                trimmed === '<<<<<<< RENAME' ||
                trimmed === '<<<<<<< MOVE_FILE' ||
                trimmed === '<<<<<<< ARCHIVE_FILE' ||
                trimmed === '<<<<<<< DELETE_FILE'
            ) {
                if (!isInsideChunk) {
                    isInsideChunk = true;
                    chunkLines = [line];
                } else {
                    chunkLines.push(line);
                }
                chunkKind = trimmed; // a COMMENT's block opens after it
                continue;
            }

            if (isInsideChunk) {
                let isReplace = false;
                let isExecute = false;
                if (trimmed === '>>>>>>> REPLACE') {
                    isReplace = true;
                } else if (trimmed === '>>>>>>> EXECUTE') {
                    isExecute = true;
                } else if (trimmed.endsWith('REPLACE')) {
                    const prefix = trimmed.slice(0, -7).replace(/\s+/g, '');
                    if (prefix.length > 0 && prefix.split('').every(c => c === '>')) {
                        isReplace = true;
                    }
                } else if (trimmed.endsWith('EXECUTE')) {
                    const prefix = trimmed.slice(0, -7).replace(/\s+/g, '');
                    if (prefix.length > 0 && prefix.split('').every(c => c === '>')) {
                        isExecute = true;
                    }
                }

                // Only REPLACE ends an edit: in its text, an EXECUTE line (a task or query example) is text.
                if (isReplace || (isExecute && !chunkKind.startsWith('<<<<<<< SEARCH'))) {
                    chunkLines.push(isExecute ? '>>>>>>> EXECUTE' : '>>>>>>> REPLACE');
                    const chunkText = chunkLines.join('\n');
                    const resolvedFile = blockFile(chunkText, currentFile || (isExecute ? 'vfs://' : null));
                    if (resolvedFile) {
                        newCells.push({ id: takeId(), file: resolvedFile, content: chunkText, active: true });
                        foundChunksInFile = true;
                    }
                    isInsideChunk = false;
                    chunkLines = [];
                } else {
                    chunkLines.push(line);
                }
            }
        }

        // A directive cut off at the end may have lost part of its path: it stays open, so the bridge refuses it.
        const cutDirective = /(RELOCATE|RENAME|MOVE_FILE|ARCHIVE_FILE|DELETE_FILE)$/.test(chunkKind);
        if (isInsideChunk && (currentFile || cutDirective)) {
            const chunkText = chunkLines.join('\n') + (cutDirective ? '' : '\n>>>>>>> REPLACE');
            newCells.push({ id: takeId(), file: blockFile(chunkText, currentFile || 'vfs://'), content: chunkText, active: true });
            foundChunksInFile = true;
        }
        flushFileFallback();
        if (newCells.length > 0) {
            BridgeStore.setState(state => {
                const existingCells = state.cells || [];
                const telPatches = state.telemetry?.patches || [];
                const failedCellIds = new Set(
                    telPatches
                        .filter(p => p.cell_id && p.status !== 'resolved' && p.status !== 'auto_skipped')
                        .map(p => p.cell_id)
                );
                const incomingFiles = new Set(newCells.map(c => c.file));

                const hasFailedInIncomingFiles = existingCells.some(
                    c => incomingFiles.has(c.file) && (!c.active || failedCellIds.has(c.id))
                );
                let mergedCells;
                if (hasFailedInIncomingFiles) {
                    const surviving = existingCells.filter(
                        c => !(incomingFiles.has(c.file) && (!c.active || failedCellIds.has(c.id)))
                    );
                    mergedCells = [...surviving, ...newCells];
                } else {
                    mergedCells = [...existingCells, ...newCells];
                }
                const nextSourceSessionId = existingCells.length === 0
                    ? incomingSessionId
                    : (state.sourceSessionId === incomingSessionId ? state.sourceSessionId : null);
                return {
                    cells: mergedCells,
                    sourceSessionId: nextSourceSessionId,
                    viewMode: 'input',
                    activeSurface: stayOnCurrentSurface ? (state.activeSurface || 'chat') : 'bridge',
                    drawerOpen: false
                };
            });
            if (!stayOnCurrentSurface) {
                BridgeStore.getState().setActiveSurface('bridge');
            }
        }
        return newCells.length;
    },
    touchedFiles,
    hasRepairable: (telemetry) => (telemetry?.patches || []).some(needsNewText),
    recomputeOptimisticTelemetry: () => {
        const state = BridgeStore.getState();
        const tel = state.telemetry;
        if (!tel || !Array.isArray(tel.patches)) return false;
        const sourcePatches = Array.isArray(tel.all_patches) ? tel.all_patches : tel.patches;
        const activeCellIds = new Set((state.cells || []).filter(c => c.active).map(c => c.id));
        const nextPatches = sourcePatches.filter(p => !p.cell_id || activeCellIds.has(p.cell_id));
        let resolved = 0;
        let autoSkipped = 0;
        let actionRequired = 0;
        let failed = 0;
        nextPatches.forEach(p => {
            if (p.status === 'resolved') resolved++;
            else if (p.status === 'auto_skipped') autoSkipped++;
            else if (p.status === 'needs_confirmation' || p.status === 'offer_deep_search' || p.status === 'syntax_error') actionRequired++;
            else failed++;
        });
        const totalPatches = nextPatches.length;
        const canCommit = totalPatches > 0 && actionRequired === 0 && failed === 0 && (resolved > 0 || autoSkipped > 0);
        BridgeStore.setState({
            viewMode: totalPatches === 0 ? 'input' : state.viewMode,
            telemetry: {
                ...tel,
                can_commit: canCommit,
                status: tel.status === 'held_for_review' ? 'held_for_review' : (canCommit ? 'dry_run_evaluated' : (actionRequired > 0 ? 'action_required' : 'failed')),  // nothing was written
                summary: {
                    total_patches: totalPatches,
                    resolved,
                    auto_skipped: autoSkipped,
                    action_required: actionRequired,
                    failed
                },
                all_patches: sourcePatches,
                patches: nextPatches
            }
        });
        return canCommit;
    },
    skipCellOptimistic: (cellId) => {
        if (!cellId) return;
        BridgeStore.setState(state => ({
            cells: (state.cells || []).map(c => c.id === cellId ? { ...c, active: false } : c)
        }));
        BridgeStore.getState().recomputeOptimisticTelemetry();
    },
    skipAllFailedCellsOptimistic: () => {
        const state = BridgeStore.getState();
        const tel = state.telemetry;
        if (!tel || !Array.isArray(tel.patches)) return;
        const failedIds = new Set(tel.patches.filter(p => p.status !== 'resolved' && p.status !== 'auto_skipped' && p.cell_id).map(p => p.cell_id));
        if (failedIds.size === 0) return;
        const nextCells = (state.cells || []).map(c => failedIds.has(c.id) ? { ...c, active: false } : c);
        BridgeStore.setState({ cells: nextCells });
        BridgeStore.getState().recomputeOptimisticTelemetry();
    },
    snapAllDeterministicAnchors: () => {
        const state = BridgeStore.getState();
        const telPatches = state.telemetry?.patches || [];
        const anchorMap = new Map();
        telPatches.forEach(p => {
            if (p.cell_id && p.actual_anchor && p.available_actions?.includes('heal_anchor')) {
                try {
                    const decoded = new TextDecoder().decode(Uint8Array.from(atob(p.actual_anchor), c => c.charCodeAt(0)));
                    anchorMap.set(p.cell_id, decoded);
                } catch (_) {}
            }
        });
        if (anchorMap.size === 0) return 0;
        const blockRegex = /^(<<<<<<< SEARCH)[ \t]*\r?\n([\s\S]*?)^(=======)/m;
        BridgeStore.setState(s => ({
            cells: (s.cells || []).map(c => {
                if (!anchorMap.has(c.id)) return c;
                return {
                    ...c,
                    content: c.content.replace(blockRegex, `$1\n${anchorMap.get(c.id)}\n$3`)
                };
            })
        }));
        return anchorMap.size;
    },
    updateCellFile: (id, file) => {
        BridgeStore.setState(state => ({ cells: state.cells.map(c => c.id === id ? pointedAt(c, file) : c) }));
    },
    takeResolvedPaths: (telemetry) => {  // State Parity: a FILE header the bridge resolved to another path (fuzzy or pinned)
        (telemetry?.patches || []).forEach(p => {
            const cell = BridgeStore.getState().cells.find(c => c.id === p.cell_id);
            if (cell && !namesItsFile(cell.content) && p.resolved_file && p.original_file !== p.resolved_file) {
                BridgeStore.getState().updateCellFile(p.cell_id, p.resolved_file);
            }
        });
    },
    updateCellText: (id, text) => {  // the patch editor's whole text: a FILE line, then the block
        const cell = BridgeStore.getState().cells.find(c => c.id === id);
        if (!cell) return;
        const header = text.match(/^<<<<<<< FILE:\s*(.+)$/m)?.[1].trim();
        const file = header ? asUri(header) : cell.file;
        const content = text.replace(/^<<<<<<< FILE:.*\n?/m, '').trim();
        BridgeStore.getState().updateCellContent(id, content);
        BridgeStore.setState(state => ({
            cells: state.cells.map(c => c.id !== id ? c : (file !== cell.file ? pointedAt(c, file) : { ...c, file: blockFile(content, file) }))
        }));
    },
    candidateAction: (c) => (c?.match_type === 'moved_path' ? 'use-moved-path' : 'confirm-candidate'),  // a moved path is rewritten, not chosen
    useMovedPath: (id, newPath) => {
        // What is written is meant (ADR 0113 §2): a person approves a moved path by rewriting it where the patch wrote
        // it: the directive's own source line, else the block's FILE header. COMMENT lines and a SEARCH's text are never touched.
        BridgeStore.getState().updateCellFile(id, newPath);
    },
    updateGroupFile: (oldFile, newFile) => {
        BridgeStore.setState(state => ({ cells: state.cells.map(c => c.file === oldFile ? pointedAt(c, newFile) : c) }));
    },
    toggleGroupActive: (file, isActive) => {
        BridgeStore.setState(state => ({ cells: state.cells.map(c => c.file === file ? { ...c, active: isActive } : c) }));
    },
    removeGroup: (file) => {
        BridgeStore.setState(state => ({ cells: state.cells.filter(c => c.file !== file) }));
    },
    applyHealedCells: (healedCellsMap) => {
        if (!healedCellsMap || typeof healedCellsMap !== 'object') return 0;
        let updatedCount = 0;
        const syncVirtual = (id, file, content) => {
            const bufUri = `yomama://${id}`;
            const fullText = `<<<<<<< FILE: ${file}\n${content}`;
            if (window.inSetu?.vfs?.syncVirtualBuffer) {
                window.inSetu.vfs.syncVirtualBuffer(bufUri, fullText);
                return;
            }
            const activeBuffers = window.inSetu?.stores?.Fs?.getState()?.activeBuffers;
            if (activeBuffers && activeBuffers[bufUri]) {
                window.inSetu.stores.Fs.getState().openBuffer(bufUri, { ...activeBuffers[bufUri], content: fullText, originalContent: fullText, fullText });
            }
        };
        BridgeStore.setState(state => ({
            cells: (state.cells || []).flatMap(c => {
                const h = healedCellsMap[c.id];
                if (!h) return [c];
                updatedCount++;
                const entries = Array.isArray(h) ? h : [h];
                return entries.map((entry, idx) => {
                    const nextId = entry.id || (idx === 0 ? c.id : `${c.id}__part_${idx + 1}`);
                    const nextFile = entry.file || c.file;
                    const nextContent = entry.content ?? c.content;
                    syncVirtual(nextId, nextFile, nextContent);
                    return { ...c, id: nextId, file: nextFile, content: nextContent };
                });
            })
        }));
        return updatedCount;
    },
    updateCellContent: (id, content) => {
        BridgeStore.setState(state => ({ cells: state.cells.map(c => c.id === id ? { ...c, content } : c) }));
    },
    toggleCellActive: (id) => {
        BridgeStore.setState(state => ({ cells: state.cells.map(c => c.id === id ? { ...c, active: !c.active } : c) }));
        BridgeStore.getState().recomputeOptimisticTelemetry();
    },
    removeCell: (id) => {
        BridgeStore.setState(state => ({ cells: state.cells.filter(c => c.id !== id) }));
    },
    swapCell: (id) => {
        const state = BridgeStore.getState();
        const isEditingThis = state.editCellId === id;
        let textToSwap = state.cells.find(c => c.id === id)?.content;
        if (isEditingThis) {
            const buffer = window.inSetu?.stores?.Fs?.getState()?.activeBuffers?.[`yomama://${id}`];
            if (buffer) textToSwap = buffer.content;
        }
        if (!textToSwap) return;

        const blockRegex = /^(<<<<<<< SEARCH)[ \t]*\r?\n([\s\S]*?)^(=======)[ \t]*\r?\n([\s\S]*?)^(>>>>>>> REPLACE)/m;
        const match = textToSwap.match(blockRegex);

        if (match) {
            const before = textToSwap.substring(0, match.index);
            const searchBlock = match[2];
            const replaceBlock = match[4];
            const after = textToSwap.substring(match.index + match[0].length);
            const swappedChunk = `${before}<<<<<<< SEARCH\n${replaceBlock}=======\n${searchBlock}>>>>>>> REPLACE${after}`;

            if (isEditingThis) {
                window.inSetu?.stores?.Fs?.getState()?.updateBuffer(`yomama://${id}`, { content: swappedChunk });
            } else {
                BridgeStore.getState().updateCellContent(id, swappedChunk.trim());
            }
        } else {
            alert("Could not cleanly parse SEARCH/REPLACE blocks to swap. Ensure '=======' is on its own line.");
        }
    },
    clearPayload: () => {
        const curEditId = BridgeStore.getState().editCellId;
        if (curEditId) {
            window.inSetu?.stores?.Fs?.getState()?.closeBuffer(`yomama://${curEditId}`);
        }
        BridgeStore.setState({ 
            cells: [], 
            sourceSessionId: null,
            resolutions: {},
            activeBridgeJobId: null,
            viewMode: 'input',
            consoleOutput: 'Ready...',
            telemetry: null,
            editCellId: null,
            editCellOriginalFile: ''
        });
        if (window.Sutram?.stores?.Layout) {
            const layout = window.Sutram.stores.Layout.getState();
            layout.closeWindow('bridge:edit-cell');
            layout.closeWindow('bridge:syntax-diff');
        }
    },
    setViewMode: (mode) => BridgeStore.setState({ viewMode: mode }),
    setConsoleOutput: (out) => BridgeStore.setState({ consoleOutput: out }),
    setTelemetry: (tel) => BridgeStore.setState({ telemetry: tel }),
    fetchFastTierStatus: async () => {
        try {
            const activeProfileId = window.inSetu?.stores?.Agent?.getState()?.activeProfileId || '';
            const qs = activeProfileId ? `&profile_id=${encodeURIComponent(activeProfileId)}` : '';
            const res = await window.inSetu.api.get(`llm/resolve_target?tier=fast${qs}`);
            if (res.ok) {
                const data = await res.json();
                const canAutoHeal = Boolean(data.can_auto_heal);
                BridgeStore.setState(state => {
                    const nextRepairMode = (!canAutoHeal && state.repairMode === 'ai_assisted')
                        ? 'algorithmic'
                        : (state.repairMode || 'algorithmic');
                    return {
                        repairMode: nextRepairMode,
                        autoHeal: nextRepairMode === 'ai_assisted' && canAutoHeal,
                        fastTierStatus: {
                            canAutoHeal,
                            reason: data.auto_heal_reason || (canAutoHeal ? `AI Auto-Repair ready (${data.model})` : 'Fast LLM tier is not configured for programmatic repair.'),
                            model: data.model || '',
                            endpointId: data.endpoint_id || '',
                            isWebChat: Boolean(data.is_web_chat)
                        }
                    };
                });
            }
        } catch (e) {
            console.warn("Failed to resolve fast LLM tier status", e);
        }
    },
    fetchHistory: async () => {
        try {
            const res = await window.inSetu.api.get('bridge/history');
            if (res.ok) {
                const data = await res.json();
                BridgeStore.setState({ historyRecords: data.history || [] });
            }
        } catch (e) {
            console.warn("Failed to fetch bridge history", e);
        }
    },
    getCompiledPayload: () => {
        const state = BridgeStore.getState();
        const activeCells = state.cells.filter(c => c.active);
        return activeCells.map(cellText).join('\n\n');
    },
    getActiveFiles: () => {
        return Array.from(new Set(BridgeStore.getState().cells.filter(c => c.active).map(c => c.file)));
    },
    copyWebChatRepairPrompt: async (api, utils, targetFileFilter = null) => {
        const bState = BridgeStore.getState();
        const tel = bState.telemetry;
        if (!tel || !Array.isArray(tel.patches)) return;
        const failedPatches = tel.patches.filter(p => needsNewText(p) && (!targetFileFilter || p.resolved_file === targetFileFilter || p.original_file === targetFileFilter));
        if (failedPatches.length === 0) return;
        const cellsById = new Map((bState.cells || []).map(c => [c.id, c]));
        const postBuffers = tel.post_valid_buffers || {};
        const filesNeeded = Array.from(new Set(failedPatches.map(p => p.resolved_file || p.original_file).filter(Boolean)));
        const bufferSections = [];
        for (const fp of filesNeeded) {
            let fileText = postBuffers[fp];
            if (fileText === undefined) {
                try {
                    const res = await api.get(`fs/fetch?file=${encodeURIComponent(fp)}`);
                    if (res.ok) fileText = await res.text();
                } catch (_) {}
            }
            if (fileText !== undefined) bufferSections.push(`=== CURRENT FILE STATE (AFTER APPLYING VALID PATCHES): ${fp} ===\n${fileText}`);
        }
        const failedBlocksText = failedPatches.map(p => {
            const cell = cellsById.get(p.cell_id);
            const fp = p.resolved_file || p.original_file || cell?.file || 'vfs://';
            const errNote = p.error_message ? `# Diagnostic: ${p.error_message}` : '';
            return `${errNote}\n<<<<<<< FILE: ${fp}\n${cell ? cell.content : ''}`.trim();
        }).join('\n\n');
        const promptText = [
            "All other patches in the batch applied cleanly. The following Yomama patch block(s) failed to anchor or had a syntax error against the updated file buffer(s):",
            "", failedBlocksText, "", ...bufferSections, "",
            "Please output ONLY the repaired Yomama patch block(s) matching the exact lines in the file state above."
        ].join('\n');
        try {  // a web chat gets no stored key either; the copy starts within the click, which iOS asks for
            await utils.copyTextFromPromise(async () => {
                const { text } = await api.postJson('bridge/scrub_prompt', { text: promptText });
                if (!text) throw new Error('no answer');
                return text;
            });
            window.inSetu.ui?.setGlobalStatus?.("📋 Copied Web-Chat Repair Prompt!", 2000);
        } catch (err) {
            window.inSetu.ui?.setGlobalStatus?.(`❌ Repair prompt not copied: ${err.message}`, 4000, true);
        }
    },
    isFileCreatedByBatch: (file, fileCells = null) => {
        const allCells = BridgeStore.getState().cells || [];
        const group = fileCells || allCells.filter(c => c.file === file);
        if (group.some(c => /<<<<<<< SEARCH[ \t]*\r?\n=======/.test(c.content || ''))) return true;
        return allCells.some(c => {
            if (!c.content || (!c.content.includes('<<<<<<< RELOCATE') && !c.content.includes('<<<<<<< MOVE_FILE'))) return false;
            const toMatch = c.content.match(/^\s*(?:TO|DEST)\s*:\s*(.+)$/im);
            if (!toMatch) return false;
            const rawTo = toMatch[1].trim();
            const normTo = window.inSetu?.vfs?.normalizeVfsURI ? window.inSetu.vfs.normalizeVfsURI(rawTo) : rawTo;
            return normTo === file;
        });
    },
    findCandidateFilesForMissingTarget: (file, fileCells = null, allRepos = []) => {
        if (!window.inSetu?.vfs?.getGlobalManifest || BridgeStore.getState().isFileCreatedByBatch(file, fileCells)) return [];
        const UriCls = window.inSetu.utils.InSetuURI;
        const mFiles = window.inSetu.vfs.getGlobalManifest().filter(f => !f.endsWith('.gitkeep') && f !== file);
        const cleanFile = file.replace(/\s*\(\d+\)(?=\.[^.\/]+$|$)/, '').trim();
        const uri = new UriCls(cleanFile);
        const targetRepo = (uri.repo || '').toLowerCase();
        const knownRepos = new Set((allRepos || []).map(r => String(r).toLowerCase()));
        const scopedFiles = (targetRepo && knownRepos.has(targetRepo))
            ? mFiles.filter(f => (new UriCls(f).repo || '').toLowerCase() === targetRepo)
            : mFiles;
        const relPath = (uri.relativePath || uri.logicalPath || '').toLowerCase();
        const segs = uri.pathSegments.map(s => s.toLowerCase());
        const basename = (uri.basename || '').toLowerCase();
        if (!basename) return [];
        if (relPath) {
            const exactRel = scopedFiles.filter(f => f.toLowerCase().endsWith('/' + relPath));
            if (exactRel.length > 0) return exactRel;
        }
        if (segs.length >= 2) {
            const parentAndBase = segs.slice(-2).join('/');
            const tailMatches = scopedFiles.filter(f => f.toLowerCase().endsWith('/' + parentAndBase));
            if (tailMatches.length > 0) return tailMatches;
        }
        const baseMatches = scopedFiles.filter(f => f.toLowerCase().endsWith('/' + basename) || f.toLowerCase() === basename);
        return (segs.length >= 2 && baseMatches.length > 1) ? [] : baseMatches;
    }
}, {
    onEvict: {
        'bridge': () => {
            BridgeStore.getState().clearPayload();
            return {};
        },
        'bridge:edit-cell': (state) => {
            if (state.editCellId) {
                window.inSetu?.stores?.Fs?.getState()?.closeBuffer(`yomama://${state.editCellId}`);
            }
            return { editCellId: null, editCellOriginalFile: '' };
        }
    }
});

window.inSetu.stores.Bridge = BridgeStore;

window.addEventListener('beforeunload', (e) => {
    const state = BridgeStore.getState();
    if (state && state.cells && state.cells.length > 0) {
        e.preventDefault();
        e.returnValue = '';
    }
});

window.addEventListener('insetu:bridge:cell-swap', (e) => {
    if (e.detail?.id) {
        BridgeStore.getState().swapCell(e.detail.id);
    }
});
