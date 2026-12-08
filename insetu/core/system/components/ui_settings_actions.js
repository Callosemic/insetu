/**
 * Settings action fields (type 'action'): one handler for every extension's buttons in the settings hub.
 * A danger action asks first; a reveal action's value goes to the clipboard and is never shown (Origins and Authority,
 * Layer 3: a secret is never rendered).
 */
window.addEventListener('sutram-settings-action', async (e) => {
    const { extName, field, resolve = () => {}, reject = () => {} } = e.detail || {};
    if (!field) return;  // not an action this handler can run
    const rawEndpoint = field.endpoint || `${extName}/action`;
    const cleanEndpoint = rawEndpoint.startsWith('/') ? rawEndpoint.substring(1) : rawEndpoint;
    const setStatus = (...args) => { if (window.inSetu?.ui?.setGlobalStatus) window.inSetu.ui.setGlobalStatus(...args); };

    // A danger action asks first, and a declined confirmation makes no request.
    const question = field.confirm || `${field.label || field.id}?`;
    const ask = () => (window.inSetu?.ui?.confirmModal
        ? window.inSetu.ui.confirmModal({ title: field.label || 'Confirm', message: question, confirmLabel: field.button_label || 'Continue', intent: 'danger' })
        : window.confirm(question));
    if (field.intent === 'danger' && !(await ask())) {
        resolve({ status: 'cancelled' });
        return;
    }

    // A reveal action's value goes to the clipboard through the gesture-safe helper (iOS) and is never rendered.
    if (field.reveal) {
        try {
            await window.inSetu.utils.copyTextFromPromise(async () => {
                const res = await window.inSetu.api.post(cleanEndpoint, {});
                const data = await res.json().catch(() => ({}));
                if (!res.ok || typeof data.value !== 'string') throw new Error(data.error || "Couldn't copy the value.");
                return data.value;
            });
            setStatus("📋 Copied to the clipboard.", 2000);
            resolve({ status: 'success' });
        } catch (err) {
            setStatus(`❌ ${err.message}`, 3000, true);
            reject(err);
        }
        return;
    }

    try {
        const res = await window.inSetu.api.post(cleanEndpoint, {});
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.error || "Action request failed.");
        }
        const data = await res.json();
        if (res.status === 202 && data.job_id) {
            window.inSetu.utils.pollJob(data.job_id, {
                onProgress: (msg) => setStatus(`⏳ ${msg}`, null),
                onComplete: (statusData) => {
                    setStatus(statusData.message || "✅ Action Completed!", 2000);
                    resolve(statusData);
                },
                onError: (err) => {
                    setStatus(`❌ ${err.message}`, 3000, true);
                    reject(err);
                }
            });
        } else {
            if (cleanEndpoint === 'llm/catalog' && data && Array.isArray(data.models)) {
                window.dispatchEvent(new CustomEvent('insetu:llm-catalog-updated', { detail: data }));
                setStatus(`✅ Synced ${data.count || data.models.length} models & tier defaults!`, 2500);
            } else {
                setStatus(data.message || "✅ Action Completed!", 2000);
            }
            resolve(data);
        }
    } catch (err) {
        setStatus(`❌ ${err.message}`, 3000, true);
        reject(err);
    }
});
