(() => {
    // Identity check panel: the agent suggests, the investigator decides.
    // All text is inserted with textContent: evidence comes from uploaded files.
    const API_BASE = (location.protocol.startsWith('http') && !['5500', '3000', '8080'].includes(location.port))
        ? location.origin : 'http://localhost:8000';
    const LABELS = {
        same_entity: 'Likely same entity',
        different_entity: 'Likely different entities',
        needs_human_review: 'Needs your review',
    };
    let ticket = 0;
    let dialog;

    const el = (tag, cls, text) => {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text !== undefined) node.textContent = text;
        return node;
    };

    async function call(path, options = {}) {
        const token = sessionStorage.getItem('chitragupta_token')
            || (window.ensureAuth ? await window.ensureAuth() : null);
        const headers = { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}) };
        const res = await fetch(API_BASE + path, { cache: 'no-store', ...options, headers });
        if (!res.ok) {
            let detail = '';
            try { detail = (await res.json()).detail || ''; } catch (_) {}
            throw new Error(detail || ('HTTP ' + res.status));
        }
        return res.json();
    }

    function evidenceBlock(title, label, item) {
        const box = el('div', 'mb-2');
        box.append(el('p', 'text-[11px] font-bold text-slate-300', title), el('p', 'text-xs text-white', label));
        const when = item.when ? ' (' + item.when + ')' : '';
        const source = [item.claim_id, item.source_file_id, item.source_ref].filter(Boolean).join(' · ');
        if (source) box.append(el('p', 'text-[11px] text-blue-300', source));
        box.append(el('p', 'text-[11px] text-slate-400',
            'Evidence: ' + (item.text || 'no claim text available') + when));
        return box;
    }

    function card(caseId, q) {
        const box = el('div', 'border border-slate-700 rounded p-3 mb-2');
        box.append(el('p', 'text-xs font-bold text-white mb-1', 'Identity check'
            + (q.status === 'skipped' ? ' (skipped earlier)' : '')));
        box.append(el('p', 'text-xs text-slate-200 mb-2', q.question));
        if (q.label_a === q.label_b) {
            box.append(el('p', 'text-xs text-slate-300', q.entity_a + ' / ' + q.entity_b));
        }
        box.append(evidenceBlock('Entity A:', q.label_a, q.evidence_a));
        box.append(evidenceBlock('Entity B:', q.label_b, q.evidence_b));

        const s = q.suggestion || {};
        const pct = typeof s.confidence === 'number' ? ' (' + Math.round(s.confidence * 100) + '%)' : '';
        const suggestion = el('div', 'mb-2');
        suggestion.append(el('p', 'text-[11px] font-bold text-slate-300', 'Agent suggestion:'),
            el('p', 'text-xs text-amber-300', (LABELS[s.recommendation] || LABELS.needs_human_review) + pct));
        if (s.reason) suggestion.append(el('p', 'text-[11px] text-slate-400', s.reason));
        if (s.source === 'heuristic') suggestion.append(el('p', 'text-[11px] text-slate-500', 'Name match only: the agent has not compared the evidence yet.'));
        box.append(suggestion);

        const status = el('p', 'text-[11px] text-red-300 mt-1');
        const row = el('div', 'flex gap-2 flex-wrap');
        [['Same entity', 'same', 'bg-emerald-700'], ['Different entities', 'different', 'bg-slate-700'],
         ['Skip for now', 'skip', 'bg-slate-800']].forEach(([text, decision, color]) => {
            const btn = el('button', 'px-2 py-1 text-xs rounded ' + color, text);
            if (decision === 'same' && q.identity_limit) return;
            btn.type = 'button';
            btn.onclick = async () => {
                row.querySelectorAll('button').forEach(b => { b.disabled = true; });
                try {
                    await call('/cases/' + encodeURIComponent(caseId) + '/identity/decisions', {
                        method: 'POST',
                        body: JSON.stringify({ entity_a: q.entity_a, entity_b: q.entity_b, decision,
                                               canonical_entity: decision === 'same' ? q.default_canonical : undefined }),
                    });
                    // The graph applies the answer; reloading it also reloads these questions.
                    if (typeof window.refreshNetworkGraph === 'function') await window.refreshNetworkGraph();
                    else await window.loadIdentityQuestions(caseId);
                } catch (err) {
                    status.textContent = 'Could not save the answer: ' + err.message;
                    row.querySelectorAll('button').forEach(b => { b.disabled = false; });
                }
            };
            row.append(btn);
        });
        box.append(row, status);
        return box;
    }

    window.clearIdentityReview = function () {
        ++ticket;
        dialog?.remove();
        document.getElementById('entity-clarifications')?.replaceChildren();
    };

    window.loadIdentityQuestions = async function (caseId) {
        const panel = document.getElementById('entity-clarifications');
        if (!panel || !caseId) return;
        const mine = ++ticket;
        if (dialog) dialog.remove();
        panel.replaceChildren(el('p', 'text-sm text-slate-300', 'Identity Resolution Agent is checking evidence…'));
        try {
            const data = await call('/cases/' + encodeURIComponent(caseId) + '/identity/questions');
            if (mine !== ticket) return;
            const pending = data.questions.filter(q => q.status === 'pending');
            if (pending.length) {
                dialog = el('dialog', 'bg-slate-900 text-white rounded-xl p-5');
                dialog.style.width = 'min(540px, 94vw)';
                dialog.style.maxHeight = '85vh';
                dialog.setAttribute('aria-label', 'Identity Resolution Agent');
                dialog.append(el('h3', 'font-bold mb-3', 'Identity Resolution Agent · ' + pending.length + ' remaining'),
                              card(caseId, pending[0]));
                if (data.review_pending) {
                    const refresh = el('button', 'text-xs text-blue-300', 'Review running · Refresh suggestion');
                    refresh.onclick = () => window.loadIdentityQuestions(caseId);
                    dialog.append(refresh);
                }
                document.body.append(dialog);
                dialog.showModal();
                dialog.oncancel = () => {
                    if (mine === ticket) panel.replaceChildren(card(caseId, pending[0]));
                };
                panel.replaceChildren(el('p', 'text-sm text-amber-300', 'Waiting for identity decisions'));
                return false;
            }
            const head = el('h3', 'text-sm font-bold text-white mb-2', 'Identity check');
            const body = data.questions.length
                ? data.questions.map(q => card(caseId, q))
                : [el('p', 'text-xs text-slate-400', 'No open identity questions. Separate records may still refer to the same entity.')];
            panel.replaceChildren(head, ...body);
            return true;
        } catch (err) {
            if (mine !== ticket) return;
            const retry = el('button', 'text-sm text-blue-300', 'Retry review');
            retry.onclick = () => window.refreshNetworkGraph
                ? window.refreshNetworkGraph() : window.loadIdentityQuestions(caseId);
            panel.replaceChildren(
                el('h3', 'text-sm font-bold text-white mb-2', 'Identity check'),
                el('p', 'text-xs text-red-300', 'Could not load identity questions: ' + err.message), retry);
        }
    };
})();
