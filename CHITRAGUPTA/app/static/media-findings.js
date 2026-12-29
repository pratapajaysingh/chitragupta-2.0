(() => {
    let version = 0;
    let timer;
    const urls = new Set();
    function clearPreviews() {
        urls.forEach(url => URL.revokeObjectURL(url));
        urls.clear();
    }
    window.addEventListener('pagehide', clearPreviews);
    const node = (tag, text) => {
        const el = document.createElement(tag);
        if (text !== undefined) el.textContent = text;
        return el;
    };
    const button = label => {
        const el = node('button', label);
        el.type = 'button';
        el.className = 'btn-custom';
        return el;
    };
    window.loadMediaFindings = async function load(caseId, runId) {
        const ticket = ++version;
        clearTimeout(timer);
        clearPreviews();
        const list = document.getElementById('media-findings');
        const status = document.getElementById('media-status');
        list.replaceChildren();
        const base = '/cases/' + encodeURIComponent(caseId) + '/media';
        try {
            const res = await window.apiFetch(base + '/findings' + (runId ? '?run_id='+encodeURIComponent(runId) : ''));
            if (ticket !== version) return;
            if (res.status === 404) { status.textContent = 'Upload evidence to start analysis.'; return; }
            if (!res.ok) throw Error('Unable to load findings.');
            const data = await res.json();
            if (ticket !== version) return;
            status.textContent = 'Analysis: ' + data.status.replaceAll('_',' ') + (data.error ? ' · '+data.error : '');
            if (!['completed','partial','failed'].includes(data.status)) {
                timer = setTimeout(() => load(caseId, data.run_id), 2500);
                return;
            }
            if (data.status === 'completed' && !data.findings.length) status.textContent += ' · No media findings.';
            for (const warning of data.warnings || []) {
                status.append(node('span', ' · '+warning.file_id+' '+warning.source_ref+' '+warning.message));
            }
            for (const f of data.findings) {
                const s = f.source;
                const audio = s.modality === 'audio';
                const row = node('article');
                row.className = 'border-t border-slate-700 py-4 space-y-2';
                const location = audio ? s.start_ms+'–'+s.end_ms+' ms' : 'frame '+s.frame_index+' at '+s.start_ms+' ms';
                row.append(node('h3',f.source_file_id+' · '+s.modality+' · '+location),node('p',f.text),
                    node('small',f.event_type+' · '+f.model_id+(f.confidence == null ? '' : ' · score '+f.confidence.toFixed(2))));
                const path = base+'/'+encodeURIComponent(data.run_id)+'/'+encodeURIComponent(f.claim_id);
                const show = button(audio ? 'Preview audio (up to 30 s)' : 'Preview frame');
                const player = node('div');
                show.onclick = async () => {
                    show.disabled = true;
                    try {
                        const r = await window.apiFetch(path+'/preview');
                        if (!r.ok) throw Error('Verified preview unavailable.');
                        const blob = await r.blob();
                        if (ticket !== version) return;
                        const src = URL.createObjectURL(blob);
                        urls.add(src);
                        const el = node(audio ? 'audio' : 'img');
                        if (audio) el.controls = true; else el.alt = location;
                        el.src = src;
                        player.replaceChildren(el);
                    } catch (err) { player.textContent = err.message; show.disabled = false; }
                };
                const summary = node('p');
                const display = review => summary.textContent = review ?
                    'Human review: '+review.decision+' · '+review.reviewer+' · '+review.reviewed_at+' '+review.comment : 'Awaiting human review';
                display(f.review);
                row.append(show,player,summary);
                if (['admin','forensic','police','prosecutor'].includes(sessionStorage.getItem('chitragupta_role'))) {
                    const decision = node('select');
                    decision.setAttribute('aria-label','Review decision for '+f.claim_id);
                    for (const v of ['needs_review','confirmed','dismissed']) {
                        const opt = node('option',v.replace('_',' ')); opt.value=v; decision.append(opt);
                    }
                    decision.value = f.review?.decision || 'needs_review';
                    const comment = node('textarea');
                    comment.setAttribute('aria-label','Reviewer note for '+f.claim_id);
                    comment.placeholder = 'Review note'; comment.maxLength = 2000; comment.value = f.review?.comment || '';
                    const save = button('Save review');
                    save.onclick = async () => {
                        save.disabled = true;
                        try {
                            const r = await window.apiFetch(path+'/review',{method:'POST',body:JSON.stringify({decision:decision.value,comment:comment.value})});
                            if (!r.ok) throw Error('Review could not be saved.');
                            display(await r.json());
                        } catch (err) { summary.textContent = err.message; } finally { save.disabled=false; }
                    };
                    row.append(decision,comment,save);
                }
                list.append(row);
            }
        } catch (err) { if (ticket === version) status.textContent = err.message; }
    };
})();
