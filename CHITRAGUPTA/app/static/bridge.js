/**
 * Chitragupta Frontend-Backend Integration Bridge
 * Connects the static UI directly to FastAPI REST APIs without modifying HTML files on disk.
 * Overrides lexical mock data and directly synchronizes the DOM with live backend state.
 */

(function () {
    console.log("[Chitragupta Bridge] Initializing backend integration bridge...");

    // Determine correct backend API base URL
    const API_BASE = (window.location.protocol.startsWith('http') && !['5500', '3000', '8080'].includes(window.location.port))
        ? window.location.origin
        : 'http://localhost:8000';

    // Ensure session has valid auth token (auto-login fallback)
    async function ensureAuth() {
        let token = sessionStorage.getItem('chitragupta_token');
        if (token) return token;
        const user = sessionStorage.getItem('chitragupta_user') || 'AGRIM JAIN';
        try {
            const res = await fetch(`${API_BASE}/auth/badge-login`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ username: user })
            });
            if (res.ok) {
                const data = await res.json();
                token = data.access_token;
                sessionStorage.setItem('chitragupta_token', token);
                sessionStorage.setItem('chitragupta_role', data.role);
                sessionStorage.setItem('chitragupta_user', data.username || user);
                return token;
            }
        } catch (e) {
            console.warn("[Chitragupta Bridge] Auto-login fallback failed:", e);
        }
        return null;
    }
    window.ensureAuth = ensureAuth;

    // Helper: authenticated fetch with auto-auth and 401 retry
    async function apiFetch(path, options = {}) {
        let token = sessionStorage.getItem('chitragupta_token');
        if (!token) {
            token = await ensureAuth();
        }
        const headers = options.headers || {};
        if (token) {
            headers['Authorization'] = `Bearer ${token}`;
        }
        if (!(options.body instanceof FormData) && !headers['Content-Type']) {
            headers['Content-Type'] = 'application/json';
        }
        let res = await fetch(`${API_BASE}${path}`, { ...options, headers });
        if (res.status === 401) {
            sessionStorage.removeItem('chitragupta_token');
            token = await ensureAuth();
            if (token) {
                headers['Authorization'] = `Bearer ${token}`;
                res = await fetch(`${API_BASE}${path}`, { ...options, headers });
            }
        }
        return res;
    }
    window.apiFetch = apiFetch;

    // -------------------------------------------------------------------------
    // PAGE 1: Login Page (index.html)
    // -------------------------------------------------------------------------
    if (document.getElementById('login-form')) {
        console.log("[Chitragupta Bridge] Hooking Login Page authentication...");
        const loginForm = document.getElementById('login-form');

        loginForm.addEventListener('submit', async function (e) {
            const usernameInput = document.getElementById('username');
            const username = usernameInput ? usernameInput.value.trim() : '';
            const photoData = window.uploadedFileData || null;

            if (!username) return;

            try {
                const res = await fetch(`${API_BASE}/auth/badge-login`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        username: username,
                        id_photo: photoData
                    })
                });

                if (res.ok) {
                    const data = await res.json();
                    sessionStorage.setItem('chitragupta_token', data.access_token);
                    sessionStorage.setItem('chitragupta_role', data.role);
                    sessionStorage.setItem('chitragupta_user', data.username || username);
                    console.log("[Chitragupta Bridge] Authentication successful:", data.role);
                } else {
                    sessionStorage.setItem('chitragupta_user', username);
                }
            } catch (err) {
                console.error("[Chitragupta Bridge] Login request error:", err);
                sessionStorage.setItem('chitragupta_user', username);
            }
        }, true);
    }

    // -------------------------------------------------------------------------
    // PAGE 2: Workspace Dashboard (dashboard.html)
    // -------------------------------------------------------------------------
    if (document.getElementById('dashboard-app-container')) {
        console.log("[Chitragupta Bridge] Hooking Dashboard Workspace...");

        let activeCaseId = sessionStorage.getItem('chitragupta_case_id');
        let reviewRunId = null;
        let publicationFailed = false;

        function reviewRoute(route) {
            const path = `/cases/${activeCaseId}/${route}`;
            // An empty publication is a snapshot too. Never request "latest".
            return `${path}?run_id=${encodeURIComponent(publicationFailed ? 'unavailable' : reviewRunId || 'unpublished')}`;
        }

        let pinGeneration = 0;
        async function pinReviewPublication() {
            const generation = ++pinGeneration;
            try {
                const response = await apiFetch(`/cases/${activeCaseId}/analysis/publication`);
                if (!response.ok) throw Error('Publication lookup failed');
                const {run_id} = await response.json();
                if (generation !== pinGeneration) return;
                publicationFailed = false;
                reviewRunId = run_id || null;
            } catch (err) {
                if (generation !== pinGeneration) return;
                publicationFailed = true;
                reviewRunId = null;
                console.warn("[Chitragupta Bridge] Published run unavailable:", err);
            }
        }
        window._currentGraphNodes = [];
        window._currentGraphEdges = [];
        window._currentFlags = [];

        // Aliases for inline script function names (dashboard.html) - must be available immediately
        // These will be assigned to the actual functions once they're defined (hoisted)
        window.refreshAgentBar = function(...args) { return loadAgents.apply(this, args); };
        window.refreshTimeline = function(...args) { return loadTimeline.apply(this, args); };
        window.refreshFlagsFeed = function(...args) { return loadFlags.apply(this, args); };
        window.refreshNetworkGraph = function(...args) { return loadGraph.apply(this, args); };
        window.refreshAuditLog = function(...args) { return loadAudit.apply(this, args); };

        function openCase(id) {
            if (id === activeCaseId) return;
            // Pending requests stay bound to the current document until unload.
            sessionStorage.setItem('chitragupta_case_id', id);
            document.getElementById('case-switcher').disabled = true;
            window.location.reload();
        }

        function hookCaseCreation() {
            const button = document.getElementById('new-case');
            const dialog = document.getElementById('case-dialog');
            const form = document.getElementById('case-form');
            const input = document.getElementById('case-name');
            const error = document.getElementById('case-error');
            const submit = document.getElementById('case-submit');
            const cancel = document.getElementById('case-cancel');
            button.disabled = false;
            button.onclick = () => {
                form.reset();
                error.textContent = '';
                dialog.showModal();
            };
            cancel.onclick = () => dialog.close();
            dialog.oncancel = event => {
                if (submit.disabled) event.preventDefault();
            };
            form.onsubmit = async event => {
                event.preventDefault();
                if (submit.disabled) return;
                const name = input.value.trim();
                if (!name) {
                    error.textContent = 'Enter a case name.';
                    return;
                }
                error.textContent = '';
                submit.disabled = cancel.disabled = true;
                try {
                    const response = await apiFetch('/cases', {
                        method: 'POST', body: JSON.stringify({name})
                    });
                    if (response.status === 403) {
                        error.textContent = 'Your account cannot create cases.';
                    } else if (response.ok) {
                        const created = await response.json();
                        openCase(created.case_id);
                        return;
                    } else {
                        error.textContent = 'Could not create the case. Please try again.';
                    }
                } catch {
                    error.textContent = 'Could not confirm creation. Reload and check the case list.';
                }
                submit.disabled = cancel.disabled = false;
            };
        }

        async function initDashboard() {
            await ensureAuth();

            const picker = document.getElementById('case-switcher');
            try {
                const response = await apiFetch('/cases');
                if (!response.ok) throw new Error('Could not list cases');
                const cases = await response.json();
                if (!cases.length) {
                    const seed = await apiFetch('/cases/active');
                    if (!seed.ok) throw new Error('Could not initialize case');
                    cases.push(await seed.json());
                }
                const selected = cases.find(c => c.case_id === activeCaseId) || cases[0];
                if (activeCaseId !== selected.case_id) window.clearIdentityReview?.();
                activeCaseId = selected.case_id;
                sessionStorage.setItem('chitragupta_case_id', activeCaseId);
                window._activeCaseId = activeCaseId;
                const label = c => `${c.case_id} · ${c.name}`;
                picker.replaceChildren(...cases.map(c => new Option(label(c), c.case_id)));
                picker.value = activeCaseId;
                picker.disabled = false;
                picker.onchange = () => openCase(picker.value);
                hookCaseCreation();
                document.querySelectorAll('[data-case-label]').forEach(el => {
                    el.textContent = label(selected);
                });
            } catch (error) {
                picker.replaceChildren(new Option('Unable to load cases. Reload to retry.'));
                console.error(error);
                return;
            }
            setInterval(loadAgents, 8000);

            // Make evidence upload available before loading dashboard panels. The
            // identity panel can wait on a slow model provider, and must not block
            // the file input from being wired to the upload endpoint.
            hookFileUpload();
            injectAnalyzeButton();

            // A run started elsewhere can finish between status and boot. Keep
            // this idle while pinned so a later failed lookup also recovers.
            let checking = false;
            setInterval(async () => {
                if (checking || reviewRunId) return;
                checking = true;
                const previous = reviewRoute('timeline');
                await pinReviewPublication();
                checking = false;
                if (previous !== reviewRoute('timeline')) {
                    await Promise.allSettled([loadTimeline(), loadFlags(), loadGraph(), loadReport()]);
                }
            }, 5000);
            await pinReviewPublication();
            // Load all published views against the same snapshot.
            await Promise.allSettled([
                loadAgents(),
                loadLLMStatus(),
                loadEvidence(),
                loadTimeline('utc'),
                loadFlags(),
                loadGraph(),
                loadAudit(),
                loadReport()
            ]);

            // 8. Load evidence-specific findings after the case is known.
            window.loadMediaFindings(activeCaseId);

            // 10. Override Report Generation
            hookReportGeneration();

            // 11. Override Logout
            hookLogout();

            // Re-render Lucide icons
            if (window.lucide) lucide.createIcons();
        }

        // --- Load & Render Agents directly to DOM ---
        const BRIDGE_STAGE_DESCRIPTIONS = {
            "Case Coordinator":           "Orchestrating pipeline…",
            "Extraction":                 "Extracting text from evidence…",
            "Extractor":                  "Extracting text from evidence…",
            "Timeline & Claims":          "Building structured claims…",
            "Claims Builder":             "Building structured claims…",
            "Contradiction Investigator": "Scanning for contradictions…",
            "Contradiction Detector":     "Scanning for contradictions…",
            "Skeptic":                    "Reviewing flags with Skeptic Agent…",
            "Report":                     "Generating investigation report…",
            "Report Agent":               "Generating investigation report…",
            "Custody":                    "Verifying cryptographic integrity…",
            "Network Analyst":            "Constructing evidence relation graph…",
            "Vault Sync":                 "Syncing case files to Obsidian vault…",
        };

        async function loadAgents() {
            try {
                const res = await apiFetch(`/cases/${activeCaseId}/agents`);
                if (res.ok) {
                    const data = await res.json();
                    const agents = data.agents || [];
                    const activeAgent = data.active_agent || null;
                    const pipelineRunning = data.pipeline_running || false;
                    const runStatus = data.run_status || 'idle';
                    const modelName = data.model || 'qwen3:4b';
                    const modelOnline = data.model_online !== false;
                    const health = data.model_health || {};
                    const modelState = health.cooldown_seconds ? `COOLDOWN ${health.cooldown_seconds}s`
                        : modelOnline ? 'ONLINE' : 'OFFLINE';

                    // Expose to dashboard JS so startAgentPolling stays in sync
                    window._activeCaseId = activeCaseId;

                    if (agents.length > 0) {
                        const container = document.getElementById('agents-bar');
                        if (container) {
                            const modelPill = `<div class="ag ${modelOnline ? 'on' : 'wait'} llm-status-pill" title="${modelName} · Last request ${health.outcome || "unknown"} · ${health.latency_ms ?? "–"} ms" style="border-color:${modelOnline ? 'var(--green2)' : 'var(--line)'};">
                                <i class="dot"></i>
                                <span style="color:${modelOnline ? 'var(--text)' : 'var(--mute)'}; font-weight:700;">${modelName}</span>
                                <span style="font-size:9px; letter-spacing:0.8px; font-weight:800; color:${modelOnline ? 'var(--green)' : 'var(--amber)'};">${modelState}</span>
                            </div>`;

                            const agentsHtml = agents.map(a => {
                                const isActive = pipelineRunning && a[0] === activeAgent;
                                const statusClass = isActive ? 'running' : a[1];
                                const runLabel = isActive
                                    ? `<span class="agent-running-label"><span class="inline-block w-2 h-2 rounded-full bg-blue-400 animate-ping mr-1"></span>Active</span>`
                                    : '';
                                return `<div class="ag ${statusClass}" title="${a[0]} · ${a[2] || statusClass}">
                                    <i class="dot"></i>
                                    <span>${a[0]}</span>
                                    ${runLabel}
                                </div>`;
                            }).join('');

                            container.innerHTML = modelPill + agentsHtml;
                        }

                        // Update pipeline banner
                        const bannerEl = document.getElementById('pipeline-status-banner');
                        if (bannerEl) {
                            if (pipelineRunning && activeAgent) {
                                const desc = data.progress_detail || BRIDGE_STAGE_DESCRIPTIONS[activeAgent] || 'Processing…';
                                bannerEl.innerHTML = `<div class="pipeline-banner flex items-center gap-2">
                                    <span class="pipeline-spinner"></span>
                                    <span style="background:#1d4ed8; color:#fff; font-size:10px; font-weight:800; padding:2px 7px; border-radius:4px; letter-spacing:0.5px;">ACTIVE AGENT</span>
                                    <strong style="color:#60a5fa;">${activeAgent}</strong>
                                    <span style="color:#94a3b8;">— ${desc}</span>
                                </div>`;
                            } else if (runStatus === 'completed') {
                                const detailText = data.progress_detail || 'Investigation Complete — all agents finished successfully.';
                                bannerEl.innerHTML = `<div class="pipeline-banner flex items-center gap-2" style="color:#34d399; background:rgba(16,185,129,0.08); border-color:rgba(16,185,129,0.25);">
                                    <i data-lucide="check-circle-2" class="w-3.5 h-3.5" style="color:#34d399;"></i>
                                    <span style="background:#065f46; color:#fff; font-size:10px; font-weight:800; padding:2px 7px; border-radius:4px; letter-spacing:0.5px;">PIPELINE STATUS</span>
                                    <strong style="color:#34d399;">Investigation Active & Verified</strong>
                                    <span style="color:#a7f3d0;">— ${detailText}</span>
                                </div>`;
                                if (window.lucide) lucide.createIcons();
                            } else {
                                bannerEl.innerHTML = '';
                            }
                        }
                    }
                }
            } catch (e) {
                console.warn("[Chitragupta Bridge] Failed to load agents:", e);
            }
        }
        window.renderAgentBar = loadAgents;
        window.loadAgents = loadAgents;

        // --- LLM Model Health Status ---
        async function loadLLMStatus() {
            // Live model health is integrated directly into loadAgents()
            return;
        }
        window.loadLLMStatus = loadLLMStatus;

        // --- Load & Render Evidence directly to DOM ---
        async function loadEvidence() {
            try {
                const res = await apiFetch(`/cases/${activeCaseId}/evidence`);
                if (res.ok) {
                    const files = await res.json();
                    const listEl = document.getElementById('selected-evidence-files');
                    if (listEl) {
                        if (files.length === 0) {
                            listEl.innerHTML = `
                                <li class="py-6 text-center text-xs text-slate-500">
                                    No evidence documents active in this case. Select files above to add evidence.
                                </li>
                            `;
                            listEl.classList.remove('hidden');
                            return;
                        }

                        const inactiveCount = files.filter(f => ['tampered', 'quarantined', 'failed'].includes(f.status)).length;

                        const headerHtml = `
                            <li class="flex items-center justify-between pb-2 mb-2 border-b border-[#2a2a2a] text-xs">
                                <span class="text-slate-400 font-semibold tracking-wide">Case Evidence Files (${files.length})</span>
                                ${inactiveCount > 0 ? `
                                    <button onclick="removeUnusedEvidence()" class="text-amber-400 hover:text-amber-300 bg-amber-950/40 border border-amber-900/40 px-2.5 py-1 rounded text-[11px] flex items-center gap-1.5 hover:bg-amber-900/30 transition-colors" title="Remove all quarantined and tampered files">
                                        <i data-lucide="trash" class="w-3 h-3"></i>
                                        <span>Purge ${inactiveCount} Inactive / Unused File${inactiveCount > 1 ? 's' : ''}</span>
                                    </button>
                                ` : ''}
                            </li>
                        `;

                        const itemsHtml = files.map(f => {
                            const isInactive = ['tampered', 'quarantined', 'failed'].includes(f.status);
                            const statusBadgeClass = f.status === 'verified'
                                ? 'text-emerald-400 bg-emerald-950/40 border border-emerald-800/40'
                                : (f.status === 'tampered'
                                    ? 'text-rose-400 bg-rose-950/40 border border-rose-800/40'
                                    : 'text-amber-400 bg-amber-950/40 border border-amber-800/40');
                            return `
                                <li data-evidence-id="${/^EV-\d+$/.test(f.file_id) ? f.file_id : ''}" tabindex="-1" class="flex items-center justify-between gap-4 py-3 border-b border-[#2a2a2a] hover:bg-[#151515] px-2 rounded">
                                    <div class="flex items-center space-x-3 truncate">
                                        <span class="mono text-emerald-400 font-bold bg-emerald-950/50 px-1.5 py-0.5 rounded border border-emerald-900/40">${f.file_id}</span>
                                        <div class="truncate">
                                            <div class="text-white text-xs font-semibold truncate max-w-[260px]">${f.original_filename}</div>
                                            <div class="text-[10px] text-slate-500 mono truncate">SHA-256: ${f.sha256 ? f.sha256.substring(0, 16) + '...' : 'pending'}</div>
                                        </div>
                                        <span class="text-[10px] bg-blue-900/40 text-blue-300 px-1.5 py-0.5 rounded font-mono">${f.file_type ? f.file_type.toUpperCase() : 'FILE'}</span>
                                    </div>
                                    <div class="flex items-center space-x-2 shrink-0 text-xs">
                                        <span class="mono text-slate-400">${(f.size_bytes / 1024).toFixed(1)} KB</span>
                                        <span class="mono ${statusBadgeClass} font-bold px-2 py-0.5 rounded text-[11px]">
                                            ${f.status ? f.status.toUpperCase() : 'SEALED'}
                                        </span>
                                        <span class="mono text-slate-500 text-[11px] hidden sm:inline">Ledger #${f.ledger_entry_no || 1}</span>
                                        <a href="${API_BASE}/evidence/${f.file_id}/download" download="${f.original_filename}" class="text-blue-400 hover:text-blue-300 px-2 py-1 bg-blue-950/40 rounded border border-blue-900/30 text-[11px]" title="Download decrypted copy">Download</a>
                                        <button onclick="removeEvidence('${f.file_id}', '${(f.original_filename || '').replace(/'/g, "\\'")}')" class="text-rose-400 hover:text-rose-300 px-2 py-1 bg-rose-950/40 rounded border border-rose-900/40 text-[11px] flex items-center gap-1 hover:bg-rose-900/30 transition-colors" title="Remove this evidence file">
                                            <i data-lucide="trash-2" class="w-3 h-3"></i>
                                            <span>Remove</span>
                                        </button>
                                    </div>
                                </li>
                            `;
                        }).join('');

                        listEl.innerHTML = headerHtml + itemsHtml;
                        listEl.classList.remove('hidden');
                        if (window.lucide) lucide.createIcons();
                    }
                }
            } catch (e) {
                console.warn("[Chitragupta Bridge] Failed to load evidence:", e);
            }
        }
        window.loadEvidence = loadEvidence;

        // --- Remove Evidence Actions ---
        window.removeEvidence = async function (fileId, filename) {
            const displayName = filename ? `${fileId} (${filename})` : fileId;
            if (!confirm(`Are you sure you want to remove evidence ${displayName} from this case?`)) {
                return;
            }

            try {
                const res = await apiFetch(`/cases/${activeCaseId}/evidence/${fileId}`, {
                    method: 'DELETE'
                });

                if (res.ok) {
                    const data = await res.json();
                    if (typeof window.showToast === 'function') {
                        window.showToast(data.message || `Removed evidence ${fileId}`, 'success');
                    }
                    await loadEvidence();
                    await loadAudit();
                } else {
                    const err = await res.json();
                    if (typeof window.showToast === 'function') {
                        window.showToast(`Failed to remove evidence: ${err.detail || 'Error'}`, 'error');
                    }
                }
            } catch (e) {
                console.error("[Chitragupta Bridge] Error removing evidence:", e);
                if (typeof window.showToast === 'function') {
                    window.showToast("Network error removing evidence file", 'error');
                }
            }
        };

        window.removeUnusedEvidence = async function () {
            if (!confirm("Are you sure you want to purge all inactive/unused evidence (tampered, quarantined, or failed files) from this case?")) {
                return;
            }

            try {
                const res = await apiFetch(`/cases/${activeCaseId}/evidence-unused`, {
                    method: 'DELETE'
                });

                if (res.ok) {
                    const data = await res.json();
                    if (typeof window.showToast === 'function') {
                        window.showToast(data.message || "Removed unused evidence files", 'success');
                    }
                    await loadEvidence();
                    await loadAudit();
                } else {
                    const err = await res.json();
                    if (typeof window.showToast === 'function') {
                        window.showToast(`Failed to purge unused evidence: ${err.detail || 'Error'}`, 'error');
                    }
                }
            } catch (e) {
                console.error("[Chitragupta Bridge] Error purging unused evidence:", e);
                if (typeof window.showToast === 'function') {
                    window.showToast("Network error purging unused evidence", 'error');
                }
            }
        };

        // --- Hook File Upload ---
        function hookFileUpload() {
            const fileInput = document.getElementById('evidence-file-input');
            if (!fileInput) return;

            const newCase = document.getElementById('new-case');
            fileInput.disabled = false;
            const picker = document.getElementById('case-switcher');
            fileInput.onchange = async function (e) {
                const files = Array.from(e.target.files || []);
                if (files.length === 0) return;

                if (typeof window.showToast === 'function') {
                    window.showToast(`Sealing ${files.length} document(s) in custody ledger...`, 'info');
                }

                newCase.disabled = picker.disabled = fileInput.disabled = true;
                try {
                    await uploadEvidence(files);
                } finally {
                    newCase.disabled = picker.disabled = fileInput.disabled = false;
                }
            };

            async function uploadEvidence(files) {
                let sealed = 0;
                for (const file of files) {
                    const formData = new FormData();
                    formData.append('upload', file);

                    try {
                        const res = await apiFetch(`/cases/${activeCaseId}/evidence`, {
                            method: 'POST',
                            body: formData
                        });

                        if (res.ok) {
                            const result = await res.json();
                            sealed++;
                            if (typeof window.showToast === 'function') {
                                window.showToast(`Sealed: ${file.name} (SHA-256: ${result.sha256.substring(0, 8)}...)`, 'success');
                            }
                        } else {
                            const err = await res.json();
                            if (typeof window.showToast === 'function') {
                                window.showToast(`Upload failed: ${err.detail || 'Error'}`, 'error');
                            }
                        }
                    } catch (err) {
                        console.error("[Chitragupta Bridge] Evidence upload error:", err);
                        if (typeof window.showToast === 'function') {
                            window.showToast(`Upload failed for ${file.name}: could not reach the backend`, 'error');
                        }
                    }
                }

                // Immediately reload evidence list, agent status & audit trail
                await loadEvidence();
                await loadAgents();
                await loadAudit();

                // Automatically kick off the AI agent investigation pipeline
                if (sealed) await triggerAnalysis();
            }
        }

        // --- Trigger Pipeline & Real-Time Polling ---
        let tracking = false;
        function showRun(stage, detail) {
            const button = document.getElementById('btn-run-analysis');
            const badge = document.getElementById('analysis-live-badge');
            const report = document.getElementById('partial-report');
            const partial = stage === 'partial';
            const retry = partial || stage === 'failed';
            tracking = !retry && stage !== 'completed';
            if (button) {
                button.disabled = tracking;
                button.querySelector('span').textContent = tracking ? 'Investigation running…'
                    : retry ? 'Resume Investigation' : 'Start Autonomous AI Investigation';
            }
            if (report) report.hidden = !partial || !canReadReport();
            if (badge) {
                badge.style.color = retry ? '#fbbf24' : '';
                badge.textContent = partial ? 'Unverified findings · ' + detail : detail;
            }
        }

        async function triggerAnalysis() {
            if (tracking) return;
            showRun('pending', 'Starting investigation…');
            try {
                const res = await apiFetch(`/cases/${activeCaseId}/analyze`, {
                    method: 'POST', signal: AbortSignal.timeout(15000)
                });
                if (!res.ok) throw Error('Unable to start investigation.');
                const data = await res.json();
                pollPipelineStatus(data.run_id);
                window.loadMediaFindings(activeCaseId, data.run_id);
            } catch (e) {
                showRun('failed', 'Could not confirm start. Resume to reconnect.');
            }
        }
        window.triggerAnalysis = triggerAnalysis;

        function pollPipelineStatus(runId) {
            let busy = false;
            let errors = 0;
            // Human-friendly stage name map
            const STAGE_LABELS = {
                "pending":                  "Case Coordinator — starting…",
                "extracting":               "Extraction Agent — reading evidence…",
                "building_claims":          "Claims Builder — structuring timeline…",
                "checking_contradictions":  "Contradiction Investigator — scanning claims…",
                "skeptic_review":           "Skeptic Agent — reviewing flags…",
                "generating_report":        "Report Agent — compiling court report…",
                "completed":                "Analysis Complete ✓",
                "failed":                   "Pipeline failed",
            };

            const interval = setInterval(async () => {
                if (busy) return;
                busy = true;
                try {
                    const res = await apiFetch(`/cases/${activeCaseId}/analysis/status?run_id=${runId}`,
                        {signal: AbortSignal.timeout(10000)});
                    if (!res.ok) throw Error('Status unavailable');
                    const data = await res.json();
                    errors = 0;
                    const stage = data.status;
                    showRun(stage, data.error_detail || data.progress_detail || STAGE_LABELS[stage] || stage);
                    if (!tracking) {
                        clearInterval(interval);
                        await pinReviewPublication();
                        const refresh = [loadEvidence(), loadTimeline('utc'), loadFlags(), loadAudit(), loadReport(), loadGraph()];
                        void Promise.allSettled(refresh);
                    }
                    void loadAgents();
                } catch (err) {
                    if (++errors >= 3) {
                        clearInterval(interval);
                        showRun('failed', 'Status unavailable. Resume to reconnect to the investigation.');
                    }
                } finally {
                    busy = false;
                }
            }, 2500);
        }

        // --- Inject Analyze Button into Evidence Workspace ---
        function injectAnalyzeButton() {
            const card = document.querySelector('#v-ev .card');
            if (card && !document.getElementById('btn-run-analysis')) {
                const btnContainer = document.createElement('div');
                btnContainer.className = 'mt-6 pt-4 border-t border-[#2a2a2a] flex flex-col sm:flex-row items-center justify-center gap-3';
                btnContainer.innerHTML = `
                    <button id="btn-run-analysis" class="btn-custom g text-xs py-2 px-4 shadow-lg shadow-emerald-950/40">
                        <i data-lucide="play" class="w-3.5 h-3.5 inline mr-1.5"></i>
                        <span>Start Autonomous AI Investigation</span>
                    </button>
                    <button hidden id="partial-report" class="btn-custom text-xs">View Partial Report</button>
                    <span id="analysis-live-badge" class="text-xs mono text-emerald-400 font-semibold"></span>
                `;
                card.appendChild(btnContainer);
                if (window.lucide) lucide.createIcons();

                const btn = document.getElementById('btn-run-analysis');
                if (btn) btn.addEventListener('click', triggerAnalysis);
                document.getElementById('partial-report').onclick = async () => {
                    await loadReport();
                    document.getElementById('report-dialog')?.showModal();
                };
                apiFetch(`/cases/${activeCaseId}/analysis/status`).then(async res => {
                    if (!res.ok) return;
                    const data = await res.json();
                    if (tracking || data.status === 'completed') return;
                    showRun(data.status, data.error_detail || data.progress_detail || 'Reconnecting…');
                    if (tracking) pollPipelineStatus(data.run_id);
                }).catch(() => {});

            }
        }

        async function showReviewUnavailable(response, viewId, route, path) {
            if (response.status !== 503 && response.status !== 409) return false;
            const {detail} = await response.json();
            if (path !== reviewRoute(route)) return false;
            const view = document.getElementById(viewId);
            if (view) view.textContent = detail || 'Review incomplete. Retry this view.';
            return true;
        }

        // --- Load & Render Timeline directly to DOM ---
        async function loadTimeline(mode = 'utc') {
            try {
                const path = reviewRoute('timeline');
                const res = await apiFetch(path);
                if (path !== reviewRoute('timeline')) return;
                if (await showReviewUnavailable(res, 'timeline-list', 'timeline', path)) return;
                if (res.ok) {
                    const data = await res.json();
                    if (path !== reviewRoute('timeline')) return;
                    if (data.events && data.events.length > 0) {
                        const list = document.getElementById('timeline-list');
                        if (list) {
                            const unknown = data.events.some(e => String(e[0]).includes('timezone unknown'));
                            list.innerHTML = (unknown ? '<p class="text-xs text-slate-400">Times without a zone use the original source clock.</p>' : '') + data.events.map((e, i) => (e[3] === 'audit' && (i === 0 || data.events[i - 1][3] !== 'audit')
                                ? '<h4 class="text-xs font-bold text-slate-400 mt-4 mb-2">SYSTEM / AUDIT ACTIVITY (not incident events)</h4>' : '') + `
                                <div class="ev ${e[4] ? 'c' : ''}">
                                    <time class="mono text-emerald-400 font-bold">${mode === 'utc' ? String(e[0]).replace(' (timezone unknown)', '') : e[1]}</time>
                                    <div class="text-sm font-semibold text-white mt-0.5">${String(e[2]).replaceAll('&','&amp;').replaceAll('<','&lt;')}</div>
                                    <div class="text-xs text-slate-400">Source: <span class="text-blue-400">${e[3]}</span></div>
                                    ${data.event_sources?.[i] ? '<details><summary>Evidence details</summary>'+graphText([
                                        data.event_sources[i].claim_id, data.event_sources[i].source_ref,
                                        data.event_sources[i].context?.source_excerpt || data.event_sources[i].text,
                                        data.event_sources[i].context?.source_excerpt_basis
                                    ].filter(Boolean).join(' · '))+'</details>' : ''}
                                </div>
                            `).join('');
                            if (data.untimed_context?.length) {
                                const details = document.createElement('details');
                                const summary = document.createElement('summary');
                                summary.textContent = 'Source qualifications without a timestamp';
                                details.append(summary);
                                for (const item of data.untimed_context) {
                                    const quote = document.createElement('p');
                                    quote.textContent = [item.source_file_id, item.source_ref, item.text].filter(Boolean).join(' · ');
                                    details.append(quote);
                                }
                                list.insertBefore(details, list.querySelector('h4'));
                            }
                        }
                    }
                }
            } catch (e) {
                console.warn("[Chitragupta Bridge] Failed to load timeline:", e);
            }
        }
        window.renderTimeline = loadTimeline;
        window.loadTimeline = loadTimeline;
        window.toggleTimelineFormat = function (mode) {
            const tzUtc = document.getElementById('tz-utc');
            const tzRaw = document.getElementById('tz-raw');
            if (tzUtc) tzUtc.className = mode === 'utc' ? 'px-3 py-1 text-xs font-bold bg-blue-600 text-white rounded-none' : 'px-3 py-1 text-xs font-bold text-slate-400 hover:text-white';
            if (tzRaw) tzRaw.className = mode === 'raw' ? 'px-3 py-1 text-xs font-bold bg-blue-600 text-white rounded-none' : 'px-3 py-1 text-xs font-bold text-slate-400 hover:text-white';
            loadTimeline(mode);
        };

        // --- Load & Render Flags directly to DOM ---
        async function loadFlags() {
            try {
                const path = reviewRoute('flags');
                const res = await apiFetch(path);
                if (path !== reviewRoute('flags')) return;
                if (await showReviewUnavailable(res, 'flags-feed-container', 'flags', path)) {
                    window._currentFlags = [];
                    return;
                }
                if (res.ok) {
                    const data = await res.json();
                    if (path !== reviewRoute('flags')) return;
                    const container = document.getElementById('flags-feed-container');
                    if (!container) return;

                    const flags = data.flags || [];
                    window._currentFlags = flags;

                    if (flags.length === 0) {
                        container.innerHTML = `
                            <div class="card p-8 text-center text-slate-400">
                                <i data-lucide="shield-check" class="w-8 h-8 mx-auto mb-2 text-emerald-400"></i>
                                <h3 class="text-sm font-bold text-white mb-1">No flags available</h3>
                            </div>
                        `;
                        if (window.lucide) lucide.createIcons();
                        return;
                    }

                    const safe = value => {
                        const node = document.createElement('span');
                        node.textContent = String(value ?? '');
                        return node.innerHTML;
                    };
                    const cards = flags.map((f, i) => `
                        <div class="card flag-item">
                            <div class="flex items-center justify-between mb-1">
                                <h3 class="text-sm font-bold text-white">${safe(f.title || (f.conflict_type ? f.conflict_type.toUpperCase() + ' Mismatch' : 'Contradiction'))}</h3>
                                <span class="badge-custom ${f.effective_verdict === 'survived' ? 'text-rose-400 bg-rose-950/40 border border-rose-900/50' : 'text-slate-400 bg-slate-800'} text-[10px]">
                                    ${safe(f.reviewer_decision || f.skeptic_verdict || (f.skeptic_reasoning ? 'Needs verification' : 'Pending Skeptic'))}
                                </span>
                            </div>
                            <p class="text-xs text-slate-300 mb-2">${safe(f.description)}</p>
                            ${f.assessment?.conditions ? `<p class="text-xs text-slate-300">Conditions: ${safe(f.assessment.conditions)}</p>` : ''}
                            ${f.assessment?.resolution ? `<p class="text-xs text-slate-300">Potential evidence: ${safe(f.assessment.resolution)}</p>` : ''}
                            ${(f.quotes || []).map(q => `<blockquote class="text-xs mb-2 whitespace-pre-wrap break-words">${safe([q.claim_id,q.source_file_id,q.source_ref,q.when,q.entities].filter(Boolean).join(' · '))}<br>${safe(q.text || 'Source unavailable')}</blockquote>`).join('')}
                            <details class="text-xs border-t border-[#2a2a2a] pt-2 mt-2" open>
                                <summary class="text-blue-400 font-bold cursor-pointer">Skeptic Agent Reasoning</summary>
                                <div class="bg-emerald-950/40 border-l-2 border-emerald-400 p-2.5 rounded-none my-2 text-emerald-200">
                                    ${safe(f.skeptic_reasoning || 'Review incomplete.')}
                                </div>
                                <div class="text-slate-400 text-[11px]">
                                    Sources: <span class="text-blue-400">${safe(f.source_a || f.claim_a || 'Evidence Note')}</span> | <span class="text-blue-400">${safe(f.source_b || f.claim_b || 'Evidence Note')}</span>
                                </div>
                            </details>
                            <textarea id="comment-${i}" placeholder="Reason for your decision (required)" class="w-full bg-[#1e1e1e] border border-[#2a2a2a] rounded-none p-2 text-xs text-white my-2 focus:outline-none focus:border-blue-500">${safe(f.reviewer_comment || '')}</textarea>
                            <div class="flex items-center space-x-2">
                                <button onclick="resolveFlag(${i}, 'Confirmed')" class="btn-custom g text-xs py-1.5 px-3">Confirm Flag</button>
                                <button onclick="resolveFlag(${i}, 'Dismissed')" class="btn-custom o text-xs py-1.5 px-3">Dismiss Flag</button>
                                <span id="res-${i}" class="text-xs font-mono font-bold ml-2 ${f.reviewer_decision ? (f.reviewer_decision.toLowerCase() === 'confirmed' ? 'text-rose-400' : 'text-slate-400') : ''}">
                                    ${f.reviewer_decision ? 'Decision: ' + safe(f.reviewer_decision) : ''}
                                </span>
                            </div>
                        </div>
                    `);
                    const explained = cards.filter((_, i) => flags[i].effective_verdict === 'explained_away');
                    container.innerHTML = cards.filter((_, i) => flags[i].effective_verdict !== 'explained_away').join('') +
                        (explained.length ? `<details><summary class="cursor-pointer text-slate-400">Compatible claims (${explained.length})</summary>${explained.join('')}</details>` : '');
                }
            } catch (e) {
                console.warn("[Chitragupta Bridge] Failed to load flags:", e);
            }
        }
        window.renderFlagsFeed = loadFlags;
        window.loadFlags = loadFlags;

        // Override resolveFlag to send review to backend
        window.resolveFlag = async function (index, status) {
            const commentBox = document.getElementById(`comment-${index}`);
            if (!commentBox || !commentBox.value.trim()) {
                if (commentBox) commentBox.classList.add('border-rose-500');
                if (typeof window.showToast === 'function') {
                    window.showToast('Please provide a decision comment first', 'error');
                }
                return;
            }

            const flagItem = (window._currentFlags && window._currentFlags[index]) || {};
            const flagId = flagItem.flag_id || `FLAG-00${index + 1}`;
            const commentText = commentBox.value.trim();

            try {
                const res = await apiFetch(`/cases/${activeCaseId}/flags/${flagId}/review`, {
                    method: 'POST',
                    body: JSON.stringify({
                        decision: status,
                        comment: commentText
                    })
                });

                if (res.ok) {
                    if (typeof window.showToast === 'function') {
                        window.showToast(`Investigator ${status} flag ${flagId}`, 'success');
                    }

                    await Promise.all([loadFlags(), loadAudit(), loadTimeline(), loadGraph(), loadReport()]);
                } else {
                    const err = await res.json();
                    if (typeof window.showToast === 'function') {
                        window.showToast(`Error: ${err.detail || 'Review failed'}`, 'error');
                    }
                }
            } catch (err) {
                console.error("[Chitragupta Bridge] Flag review error:", err);
            }
        };

        // --- Load & Render Network Graph directly to DOM ---
        const graphText = window.graphText = value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');

        // Swap grid positions to shorten strong links while keeping labels separated.
        function positionNodes(nodes, edges, columns) {
            const slots = nodes.map((_, i) => ({x: 100 + (i % columns) * 192, y: 68 + Math.floor(i / columns) * 132}));
            const indices = new Map(nodes.map((n, i) => [n.id, i]));
            const links = nodes.map(() => []);
            for (const e of edges) {
                const a = indices.get(e.source), b = indices.get(e.target);
                if (a == null || b == null || e.evidence_level === 'co_occurrence') continue;
                const weight = e.conflict ? 5 : 1;
                links[a].push([b, weight]);
                links[b].push([a, weight]);
            }
            const cost = i => links[i].reduce((sum, [j, w]) => sum + w * Math.hypot(
                slots[i].x - slots[j].x, slots[i].y - slots[j].y) ** 2, 0);
            if (nodes.length <= 100) {
                for (let pass = 0; pass < 3; pass++) {
                    for (let i = 0; i < nodes.length; i++) {
                        for (let j = i + 1; j < nodes.length; j++) {
                            const before = cost(i) + cost(j);
                            [slots[i], slots[j]] = [slots[j], slots[i]];
                            if (cost(i) + cost(j) >= before) [slots[i], slots[j]] = [slots[j], slots[i]];
                        }
                    }
                }
            }
            return nodes.map((n, i) => ({...n, ...slots[i], radius: Math.min(18, 10 + (n.degree || 1))}));
        }

        const layerVisible = (level, includeWeak) => includeWeak || level !== 'co_occurrence';

        function visibleGraph(nodes, edges, options) {
            const all = nodes.filter(n => {
                if (n.type === 'claim') return options.claims && (!options.review || n.review_statuses?.includes(options.review));
                if (n.type === 'event') return options.events;
                return !options.entityType || n.type === options.entityType;
            });
            const adjacency = new Map(all.map(n => [n.id, new Set()]));
            const eligible = edges.filter(e => layerVisible(e.evidence_level, options.weak)
                && (!options.review || !e.review_status || e.review_status === options.review));
            for (const e of eligible) {
                if (!adjacency.has(e.source) || !adjacency.has(e.target)) continue;
                adjacency.get(e.source).add(e.target);
                adjacency.get(e.target).add(e.source);
            }
            const visited = new Set(), groups = new Map(), isolated = new Set();
            for (const n of all) {
                if (visited.has(n.id)) continue;
                if (!adjacency.get(n.id).size) { isolated.add(n.id); continue; }
                const members = new Set([n.id]);
                for (const id of members) {
                    visited.add(id);
                    for (const next of adjacency.get(id)) members.add(next);
                }
                groups.set(n.id, {label: n.label || n.id, members});
            }
            if (isolated.size) groups.set('@isolated', {label: 'Unlinked', members: isolated});
            const group = groups.get(options.group);
            const choices = group ? all.filter(n => group.members.has(n.id)) : all;
            const ids = new Set(choices.map(n => n.id));
            const focus = ids.has(options.focus) ? options.focus : '';
            const visible = focus ? choices.filter(n => n.id === focus || adjacency.get(focus).has(n.id)) : choices;
            const shown = new Set(visible.map(n => n.id));
            const links = eligible.filter(e => shown.has(e.source) && shown.has(e.target)
                && (!focus || e.source === focus || e.target === focus));
            return {groups, group: group ? options.group : '', choices, focus, nodes: visible, edges: links};
        }

        function updateSelectors(view, group, focus) {
            if (group) {
                group.replaceChildren(new Option('All groups', ''));
                for (const [id, component] of view.groups) {
                    group.add(new Option(component.label + ' · ' + component.members.size, id));
                }
                group.value = view.group;
            }
            focus.replaceChildren(new Option('All entities', ''));
            view.choices.forEach(n => focus.add(new Option(n.label || n.id, n.id)));
            focus.value = view.focus;
        }

        function layoutGraph(graph, selected) {
            const radial = selected && graph.nodes.length >= 4 && graph.nodes.length <= 15;
            const columns = radial ? 5 : Math.max(2, Math.min(6, Math.ceil(Math.sqrt(graph.nodes.length))));
            const mappedNodes = positionNodes(graph.nodes, graph.edges || [], columns);

            const totalH = radial ? 570 : Math.ceil(mappedNodes.length / columns) * 132 + 26;
            if (radial) {
                let i = 0;
                for (const n of mappedNodes) {
                    const hub = n.id === selected;
                    const angle = hub ? 0 : (2 * Math.PI * i++ / (mappedNodes.length - 1));
                    n.x = 484 + (hub ? 0 : 380 * Math.cos(angle));
                    n.y = 275 + (hub ? 0 : 214 * Math.sin(angle));
                }
            }
            return {radial, columns, mappedNodes, totalH};
        }

        function drawGraph(svg, graph, selected, zoom, layout) {
            const {radial, columns, mappedNodes, totalH} = layout;
            const dense = mappedNodes.length > 12 || graph.edges.filter(e => layerVisible(e.evidence_level, false)).length > 14;
            svg.setAttribute('viewBox', `0 0 ${columns * 192 + 8} ${totalH}`);
            svg.style.width = (zoom * 100) + '%';
            svg.style.minWidth = columns * 156 * zoom + 'px';
            svg.style.minHeight = Math.min(420, totalH) + 'px';
            const pairs = new Map();
            const captions = mappedNodes.flatMap(n => [
                {x:n.x, y:n.y, half:n.radius + 4, clearance:n.radius + 9},
                {x:n.x, y:n.y+n.radius+14, half:Math.min(90, n.label?.length * 3.3 || 30)}
            ]);
            function edgeCaption(relation, x, y, color) {
                const half = relation.length * 3.5 + 5;
                if (x < half || x + half > columns * 192 + 8) return;
                for (const offset of [0, -15, 15, -30, 30, -45, 45]) {
                    if (y+offset < 12 || y+offset > totalH-5) continue;
                    if (captions.some(p => Math.abs(x-p.x) < half+p.half && Math.abs(y+offset-p.y) < (p.clearance || 14))) continue;
                    captions.push({x, y:y+offset, half});
                    return `<text x="${x}" y="${y+offset}" text-anchor="middle" font-size="10" stroke="#10141a" stroke-width="4" paint-order="stroke" fill="${color}">${relation}</text>`;
                }
                return '';
            }
            // Map edges
            let linesHTML = '';
            if (graph.edges && graph.edges.length > 0) {
                linesHTML = graph.edges.map(e => {
                    let sourceIdx = typeof e.source === 'number' ? e.source : mappedNodes.findIndex(n => n.id === e.source);
                    let targetIdx = typeof e.target === 'number' ? e.target : mappedNodes.findIndex(n => n.id === e.target);
                    if (sourceIdx === -1 || targetIdx === -1) return '';
                    const n1 = mappedNodes[sourceIdx];
                    const n2 = mappedNodes[targetIdx];
                    const isConflict = !!e.conflict;
                    const weak = !isConflict && e.evidence_level !== 'explicit_relation';
                    const pair = [sourceIdx, targetIdx].sort().join('-');
                    const lane = weak && e.evidence_level === "co_occurrence" ? 0 : (pairs.get(pair) || 0);
                    if (e.evidence_level !== "co_occurrence") pairs.set(pair, lane + 1);
                    const dx = n2.x - n1.x, dy = n2.y - n1.y, length = Math.hypot(dx, dy) || 1;
                    let bend = (sourceIdx > targetIdx ? -1 : 1) * (lane % 2 ? -1 : 1) * (Math.min(110, length * .18) + 26 * lane);
                    // Route the curve clear of intermediate nodes. Its offset at t is 2t(1-t) times the bend.
                    if (radial && !lane) bend = 0;
                    else if (!weak && mappedNodes.length <= 100) {
                        const obstacles = mappedNodes.map(n => {
                            const t = ((n.x-n1.x)*dx + (n.y-n1.y)*dy) / (length*length);
                            const side = ((n.y-n1.y)*dx - (n.x-n1.x)*dy) / length;
                            return {t, side, radius:n.radius+9};
                        }).filter(p => p.t > 0 && p.t < 1);
                        const clear = b => obstacles.every(p => Math.abs(p.side-2*p.t*(1-p.t)*b) > p.radius);
                        bend = [bend, -bend, bend*2, -bend*2, 0].find(clear) ?? bend;
                    }
                    const x = (n1.x + n2.x) / 2 - dy / length * bend;
                    const y = (n1.y + n2.y) / 2 + dx / length * bend;
                    const end = Math.hypot(n2.x - x, n2.y - y) || 1;
                    const tx = n2.x - (n2.x - x) / end * (n2.radius + 3);
                    const ty = n2.y - (n2.y - y) / end * (n2.radius + 3);
                    const relation = graphText(e.relation || '').replaceAll('_', ' ');
                    return `
                        <g data-from="${sourceIdx}" data-to="${targetIdx}" data-evidence="${e.evidence_level === 'co_occurrence' ? 'weak' : 'strong'}">
                        <path d="M ${n1.x} ${n1.y} Q ${x} ${y} ${tx} ${ty}" fill="none"
                              ${e.directed ? 'marker-end="url(#direction)"' : ''}
                              data-from="${sourceIdx}" data-to="${targetIdx}"
                              data-evidence="${weak && e.evidence_level !== 'uncertain' ? 'weak' : 'strong'}"
                              stroke="${isConflict ? '#ff4d5e' : e.evidence_level === 'uncertain' ? '#fbbf24' : weak ? '#f2b84b' : '#3b8cff'}"
                              stroke-width="${isConflict ? 3 : weak ? 1 : 2}"
                              stroke-opacity="${weak ? (e.evidence_level === 'uncertain' ? 0.85 : 0.28) : 1}"
                              ${isConflict || e.evidence_level === 'uncertain' ? 'stroke-dasharray="6 4"' : ''}><title>${graphText([e.directed ? e.source+' -> '+e.target : '', e.relation, e.evidence_level, ...(e.quotes || []).map(q=>[q.claim_id,q.source_file_id,q.source_ref,q.when,q.text].filter(Boolean).join(' - ')), ...(e.claims || [])].join(' · '))}</title></path>
                        ${(dense && zoom < 1.6 && !selected && !isConflict && e.evidence_level !== 'uncertain') || (weak && e.evidence_level !== 'uncertain') ? '' : edgeCaption(relation, (n1.x+n2.x+2*x)/4, (n1.y+n2.y+2*y)/4, isConflict ? '#ff7582' : weak ? '#fbbf24' : '#a0caff')}
                        </g>`;
                }).join('');
            }

            const graphShortLabel = value => value.length > 24 ? value.slice(0, 15) + "…" + value.slice(-7) : value;
            let nodesHTML = mappedNodes.map((n, i) => `
                <g class="node" tabindex="0" role="button" onclick="pickNode(${i})"
                   onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();pickNode(${i})}">
                    <title>${graphText(n.label || n.id)}</title><circle cx="${n.x}" cy="${n.y}" r="${n.radius}"
                            fill="${window.graphColor?.(n.type) || '#3b8cff'}"
                            fill-opacity="1"
                            ${n.radius >= 18 ? 'stroke="#fff" stroke-width="2"' : ''}/>
                    <text x="${n.x}" y="${n.y + n.radius + 14}" text-anchor="middle" font-size="12" stroke="#10141a" stroke-width="4" paint-order="stroke" fill="#dee7f2">
                        ${graphShortLabel(n.label || n.id).replace(/[&<>"']/g, ch => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[ch]))}
                    </text>
                </g>
            `).join('');

            svg.innerHTML = '<defs><marker id="direction" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><polygon points="0,0 6,3 0,6" fill="#80b7ff"/></marker></defs>' + linesHTML + nodesHTML;
        }

        function syncGraph(graph) {
            window._currentGraphNodes = graph.nodes;
            window._currentGraphEdges = graph.edges;
            window._graphEvents = graph.nodes.length ? graph.events || [] : [];
            window._graphTimeline = graph.nodes.length ? graph.timeline_events || [] : [];
            window.applyGraphJSON?.(graph);
        }

        async function loadGraph() {
            try {
                const caseId = activeCaseId;
                if (!caseId || !await window.loadIdentityQuestions(caseId) || caseId !== activeCaseId) return;
                const path = reviewRoute('graph');
                const res = await apiFetch(path);
                if (path !== reviewRoute('graph')) return;
                if (caseId !== activeCaseId) return;
                if (await showReviewUnavailable(res, 'graph-side-panel', 'graph', path)) {
                    for (const id of ['graph-group','graph-focus','graph-scale','show-claims','show-cooccurrence',
                                      'graph-entity-type','graph-claim-review','show-events']) {
                        const control = document.getElementById(id);
                        if (control) control.onchange = null;
                    }
                    for (const id of ['graph-group','graph-focus','graph-summary','network-svg']) {
                        document.getElementById(id)?.replaceChildren();
                    }
                    syncGraph({nodes: [], edges: []});
                    if (window.graphMode === '3d') window.render3DGraph?.();
                    return;
                }
                if (res.ok) {
                    const graph = await res.json();
                    if (path !== reviewRoute('graph')) return;
                    if (graph.disputes) {
                        graph.nodes = graph.nodes.concat(graph.disputes.nodes);
                        graph.edges = graph.edges.concat(graph.disputes.edges);
                    }
                    if (caseId !== activeCaseId) return;
                    if (Array.isArray(graph.nodes)) {
                        const sourceNodes = graph.nodes, sourceEdges = graph.edges || [];
                        const panel = document.getElementById('graph-side-panel');
                        const resetDetails = () => {
                            if (panel) panel.textContent = 'Select a node to inspect relationships, claims and sources.';
                        };
                        const claims = document.getElementById('show-claims');
                        const focus = document.getElementById('graph-focus');
                        const toggle = document.getElementById('show-cooccurrence');
                        const group = document.getElementById('graph-group');
                        const scale = document.getElementById('graph-scale');
                        const eventToggle = document.getElementById('show-events');
                        const entityType = document.getElementById('graph-entity-type');
                        const review = document.getElementById('graph-claim-review');
                        const timeline = graph.timeline_events || [];
                        const eventNodes = timeline.map(event => ({
                            id: event.id, type: 'event', label: event.when + ' · ' + event.claim_id,
                            description: event.event_status === 'scheduled' ? 'Scheduled' : '',
                        }));
                        const eventEdges = timeline.flatMap(event => event.entities.map(entity => ({
                            source: event.id, target: entity, relation: 'mentions',
                            evidence_level: 'explicit_relation', claims: [event.claim_id],
                        })));
                        if (entityType) {
                            const selected = entityType.value;
                            const types = [...new Set(sourceNodes.map(node => node.type)
                                .filter(type => type && type !== 'claim' && type !== 'event'))].sort();
                            entityType.replaceChildren(new Option('All types', ''),
                                ...types.map(type => new Option(type.replaceAll('_', ' '), type)));
                            entityType.value = types.includes(selected) ? selected : '';
                        }
                        function redraw() {
                            if (path !== reviewRoute('graph')) return;
                            const showEvents = !!eventToggle?.checked;
                            const view = visibleGraph(showEvents ? sourceNodes.concat(eventNodes) : sourceNodes,
                                showEvents ? sourceEdges.concat(eventEdges) : sourceEdges, {
                                claims: !claims || claims.checked, weak: toggle.checked, events: showEvents,
                                entityType: entityType?.value, review: review?.value,
                                group: group?.value, focus: focus.value
                            });
                            updateSelectors(view, group, focus);
                            graph.nodes = view.nodes;
                            graph.edges = view.edges;
                            const summary = document.getElementById('graph-summary');
                            if (summary) {
                                const shownClaims = graph.nodes.filter(node => node.type === 'claim').length;
                                const shownEvents = graph.nodes.filter(node => node.type === 'event').length;
                                const counts = graph.summary;
                                summary.textContent = [
                                    (graph.nodes.length - shownClaims - shownEvents) + ' shown entities',
                                    shownClaims + ' shown dispute claims',
                                    showEvents ? shownEvents + ' shown events' : '',
                                    graph.edges.length + ' links',
                                    counts && counts.total_timeline_events + ' timeline entries',
                                    counts && counts.total_claims + ' extracted claims',
                                ].filter(Boolean).join(' · ');
                            }
                            syncGraph(graph);
                            const svg = document.getElementById('network-svg');
                            if (!graph.nodes.length) {
                                svg?.replaceChildren();
                                if (panel) panel.textContent = 'No entities to display. Check analysis status and graph filters.';
                            } else if (svg) {
                                const layout = layoutGraph(graph, view.focus);
                                const {mappedNodes} = layout;
                                window._currentGraphNodes = mappedNodes;
                                drawGraph(svg, graph, view.focus, Number(scale?.value) || 1, layout);
                                if (view.focus) window.pickNode(view.nodes.findIndex(node => node.id === view.focus));
                                else resetDetails();
                            }
                            if (window.graphMode === '3d') window.render3DGraph?.();
                        }
                        if (group) group.onchange = () => {
                            focus.value = '';
                            resetDetails();
                            redraw();
                        };
                        if (scale) scale.onchange = redraw;
                        for (const filter of [entityType, review, eventToggle]) {
                            if (filter) filter.onchange = () => {
                                if (group) group.value = '';
                                focus.value = '';
                                redraw();
                            };
                        }
                        toggle.onchange = redraw;
                        focus.onchange = redraw;
                        if (claims) claims.onchange = () => {
                            redraw();
                            if (!focus.value) resetDetails();
                        };
                        redraw();
                    }
                }
            } catch (e) {
                console.warn("[Chitragupta Bridge] Failed to load graph:", e);
            }
        }
        window.renderNetworkGraph = loadGraph;
        window.loadGraph = loadGraph;

        window.setGraphMode = function(mode) {
            window.graphMode = (mode === '3d' && typeof ForceGraph3D !== 'undefined') ? '3d' : '2d';
            const el = document.getElementById('network-3d');
            const svg = document.getElementById('network-svg');
            const b3d = document.getElementById('gm-3d');
            const b2d = document.getElementById('gm-2d');

            const zoomControl = document.getElementById('graph-scale-label');
            if (zoomControl) zoomControl.hidden = window.graphMode === '3d';
            if (el) el.classList.toggle('hidden', window.graphMode !== '3d');
            if (svg) svg.classList.toggle('hidden', window.graphMode !== '2d');
            if (b3d) b3d.className = 'px-3 py-1 ' + (window.graphMode === '3d' ? 'bg-blue-600 text-white' : 'bg-[#1e1e1e] text-slate-400');
            if (b2d) b2d.className = 'px-3 py-1 ' + (window.graphMode === '2d' ? 'bg-blue-600 text-white' : 'bg-[#1e1e1e] text-slate-400');

            if (window.graphMode === '3d' && typeof window.render3DGraph === 'function') {
                window.render3DGraph();
            } else if (window.graphMode === '2d') {
                loadGraph();
            }
        };

        window.pickNode = function (index) {
            const n = (window._currentGraphNodes && window._currentGraphNodes[index]) || (typeof nodes !== 'undefined' && nodes[index]);
            if (!n) return;
            const focus = document.getElementById('graph-focus');
            if (focus && focus.value !== n.id && window.graphMode !== '3d') {
                focus.value = n.id;
                focus.onchange?.();
                return;
            }
            const panel = document.getElementById('graph-side-panel');
            if (panel) {
                const names = new Map(window._currentGraphNodes.map(node => [node.id, node.label]));
                const links = window._currentGraphEdges.filter(e => e.source === n.id || e.target === n.id);
                const events = n.type === 'event'
                    ? (window._graphTimeline || []).filter(e => e.id === n.id)
                    : (window._graphEvents || []).filter(e => e.entities.includes(n.id) || 'CLAIM-' + e.id === n.id);
                const details = links.filter(e => e.evidence_level !== 'co_occurrence').map(e =>
                    [names.get(e.source), String(e.relation).replaceAll('_', ' '), names.get(e.target),
                     e.rationale, e.assessment?.conditions, e.assessment?.resolution,
                     ...(e.rationale ? e.quotes || [] : []).map(q => [q.claim_id, q.source_file_id, q.source_ref, q.when,
                         q.context?.source_excerpt || q.text, q.context?.source_excerpt_basis,
                         ...(q.context?.qualifiers || [])].filter(Boolean).join(' | '))
                    ].filter(Boolean).join(' · '));
                panel.style.whiteSpace = 'pre-wrap';
                panel.style.overflowWrap = 'anywhere';
                panel.textContent = [n.label + ' · ' + n.type, n.description, ...details, ...events.map(e =>
                    [e.claim_id || e.id, e.source_file_id, e.source_ref, e.text,
                     'Status: ' + (e.context?.epistemic_status || 'unverified_assertion'),
                     ...(e.context?.qualifiers || []),
                     e.context?.underlying_source ? 'Described source: ' + e.context.underlying_source : '',
                     e.context?.source_excerpt ? 'Source excerpt: ' + e.context.source_excerpt : '',
                     (e.context?.source_excerpt ? e.context?.source_excerpt_basis : e.context?.extraction_text_basis)].filter(Boolean).join(' | '))].filter(Boolean).join('\n\n');
                for (const file of new Set(events.map(e => e.source_file_id).filter(id => /^EV-\d+$/.test(id)))) {
                    const control = document.createElement('button');
                    control.className = 'btn-custom b text-xs m-1';
                    control.textContent = 'Open evidence ' + file;
                    control.onclick = async () => {
                        const selectedCase = activeCaseId;
                        window.switchNavTab('ev');
                        await loadEvidence();
                        if (selectedCase !== activeCaseId) return;
                        const row = document.querySelector('[data-evidence-id="' + file + '"]');
                        row?.scrollIntoView({block: 'nearest'});
                        row?.focus();
                    };
                    panel.append(control);
                }
            }
        };

        // --- Load & Render Audit Trail directly to DOM ---
        async function loadAudit() {
            try {
                const res = await apiFetch(`/cases/${activeCaseId}/audit`);
                if (res.ok) {
                    const data = await res.json();
                    if (data.logs && data.logs.length > 0) {
                        const tbody = document.getElementById('audit-log-rows');
                        if (tbody) {
                            tbody.innerHTML = data.logs.map(l => `
                                <tr>
                                    <td class="p-3 mono text-slate-400">${l[0]}</td>
                                    <td class="p-3 text-slate-300 font-semibold">${l[1]}</td>
                                    <td class="p-3 text-slate-200">${l[2]}</td>
                                </tr>
                            `).join('');
                        }
                    }
                }
            } catch (e) {
                console.warn("[Chitragupta Bridge] Failed to load audit trail:", e);
            }
        }
        window.renderAuditLog = loadAudit;
        window.loadAudit = loadAudit;

        // --- Court Ready Report Generation, Preview & Download ---
        function canReadReport() {
            return ['prosecutor', 'judge', 'admin'].includes(sessionStorage.getItem('chitragupta_role'));
        }

        let reportObjective = '';
        const reportRoute = kind => {
            const path = reviewRoute(kind);
            return reportObjective ? path + (path.includes('?') ? '&' : '?') + 'objective=' + reportObjective : path;
        };
        window.setReportObjective = value => {
            reportObjective = ['chronology', 'identity', 'evidence_recovery'].includes(value) ? value : '';
            loadReport();
        };

        async function loadReport() {
            const msgEl = document.getElementById('report-status-msg');
            if (!canReadReport()) {
                const notice = 'Court reports are available to prosecutors, judges and administrators.';
                if (msgEl) msgEl.textContent = notice;
                const preview = document.getElementById('v-rp');
                if (preview) preview.textContent = notice;
                window._latestReport = null;
                return null;
            }
            if (msgEl) msgEl.textContent = "Loading investigation report…";

            let report = null;
            let error = 'Report unavailable. Check the investigation status and retry.';
            const path = reportRoute('report');
            try {
                const res = await apiFetch(path);
                if (path !== reportRoute('report')) return;
                if (res.status === 409 || res.status === 503) error = (await res.json()).detail || error;
                if (res.ok) {
                    report = await res.json();
                    if (path !== reportRoute('report')) return;
                }
            } catch (e) {
                console.warn("[Chitragupta Bridge] Failed to load JSON report:", e);
            }

            if (path !== reportRoute('report')) return;
            if (msgEl) msgEl.textContent = "";

            if (!report) {
                window._latestReport = null;
                document.getElementById('court-report-preview')?.remove();
                if (msgEl) msgEl.textContent = error;
                return null;
            }

            window._latestReport = report;

            const dialogList = document.querySelector('#report-dialog ul');
            if (dialogList && report.case_summary) {
                const cs = report.case_summary;
                dialogList.innerHTML = `
                    ${report.analysis_status === 'partial' ? '<li class="text-amber-400">Partial report · Incomplete checks remain unverified</li>' : ''}
                    <li><b>${cs.total_evidence_files || 0}</b> files: <b>${cs.verified_files || 0}</b> integrity verified, <b>${cs.tampered_files || 0}</b> tampered, <b>${cs.quarantined_files || 0}</b> quarantined. Integrity does not establish factual accuracy.</li>
                    <li><b>${cs.total_claims_extracted || 0}</b> extracted timeline claims</li>
                    <li><b>${cs.candidate_flags ?? cs.total_contradictions_found ?? 0}</b> candidate flags: <span class="font-bold text-rose-600">${cs.contradictions_survived || 0} survived review</span>, <span class="font-bold text-slate-600">${cs.contradictions_explained || 0} explained away</span></li>
                    <li>Entity Network: <b>${cs.total_entities_identified || 0}</b> entities cross-referenced</li>
                    <li class="mono text-[11px] text-emerald-600 font-bold">SHA-256 Seal: ${(report.report_hash_sha256 || '').slice(0, 24)}…</li>
                `;
            }

            // 2. Render Full Court-Ready Report preview in #v-rp
            renderReportPreview(report);

            return report;
        }
        window.loadReport = loadReport;

        function renderReportPreview(report) {
            const container = document.getElementById('v-rp');
            if (!container) return;

            let previewEl = document.getElementById('court-report-preview');
            if (!previewEl) {
                previewEl = document.createElement('div');
                previewEl.id = 'court-report-preview';
                previewEl.className = 'mt-6 space-y-6';
                container.appendChild(previewEl);
            }

            const s = report.case_summary || {};
            const evidence = report.evidence_inventory || [];
            const timeline = report.timeline || [];
            const survived = report.contradictions_survived || [];
            const dismissed = report.contradictions_dismissed || [];
            const leads = report.investigation_leads || [];
            const eg = report.entity_graph_summary || {};
            const coverage = s.comparison_coverage;
            const coverageRows = coverage ? [
                ['Written pairs', coverage.written],
                ['Written-to-media pairs', coverage.written_media],
            ].map(([label, counts]) =>
                `<li>${label} · ${Number(counts.evaluated)} assessed · ${Number(counts.screened)} screened out · ${Number(counts.unevaluated)} unevaluated</li>`
            ).join('') : '';

            const evidenceRows = evidence.map(e => `
                <tr class="border-b border-[#222]">
                    <td class="p-3 mono font-bold text-blue-400">${e.file_id || '-'}</td>
                    <td class="p-3 text-slate-200 font-medium">${graphText(e.filename || '-')}</td>
                    <td class="p-3">
                        <span class="badge-custom ${e.status === 'verified' ? 'ok' : 'err'} text-[10px] uppercase font-bold">
                            ${graphText(e.status === 'verified' ? 'Integrity verified' : e.status || 'unknown')}
                        </span>
                    </td>
                    <td class="p-3 mono text-slate-400 text-xs truncate max-w-[150px]" title="${e.sha256 || ''}">
                        ${e.sha256 ? e.sha256.slice(0, 16) + '…' : '(none)'}
                    </td>
                    <td class="p-3 mono text-slate-400 text-xs">#${e.ledger_entry ?? '-'}</td>
                    <td class="p-3 text-slate-400 text-xs">${e.uploaded_at || '-'}</td>
                </tr>
            `).join('');

            const survivedCards = survived.length ? survived.map(f => `
                <div class="p-3.5 bg-[#181818] border-l-4 border-rose-500 border border-[#2a2a2a] flex flex-col gap-1.5">
                    <div class="flex items-center justify-between">
                        <span class="mono text-xs font-black text-rose-400">${graphText(f.flag_id || 'FLAG')} · ${graphText(f.conflict_type ? f.conflict_type.toUpperCase() : 'CONFLICT')}</span>
                        <span class="badge-custom err text-[10px]">SURVIVED SKEPTIC REVIEW</span>
                    </div>
                    <p class="text-xs text-slate-200 leading-relaxed">${graphText(f.description || '')}</p>
                    <div class="flex items-center gap-4 text-[11px] mono text-slate-400 mt-1">
                        <span>Claim A: <b class="text-slate-300">${graphText(f.claim_a || '-')}</b></span>
                        <span>Claim B: <b class="text-slate-300">${graphText(f.claim_b || '-')}</b></span>
                    </div>
                </div>
            `).join('') : '<p class="text-xs text-slate-400 p-3 italic">No surviving contradictions detected.</p>';

            const evidenceNotes = [
                ['Reported observations', report.findings?.observations],
                ['Source limitations', report.findings?.limitations],
                ['Verification tasks', leads.some(l => l.claim_ids?.length) ? [] : report.findings?.verification_tasks],
                ['Playback overlap only', report.media_alignment?.map(m =>
                    [m.file_id, m.audio, m.frames.join(', ')].join(' · '))]
            ].filter(([,items]) => items?.length).map(([title,items]) =>
                `<details open class="card text-xs leading-relaxed"><summary class="font-bold cursor-pointer">${title} (${items.length})</summary>
                 <ul class="list-disc pl-5 mt-2 space-y-2">${items.map(v => '<li>' + graphText(v) + '</li>').join('')}</ul></details>`).join('');
            const timelineRows = timeline.map(t => `
                <tr class="border-b border-[#222]">
                    <td class="p-2.5 mono text-xs text-emerald-400 font-bold">${t.approximate ? '≈ ' : ''}${graphText(t.when || '-')}</td>
                    <td class="p-2.5 text-xs text-slate-200">${graphText(t.text || '-')}
                        <small class="block text-slate-400">${graphText([t.claim_id, t.source_file_id, t.source_ref].filter(Boolean).join(' · '))}</small>
                        ${t.context?.underlying_source ? `<small class="block text-slate-400">Source described in artifact: ${graphText(t.context.underlying_source)}</small>` : ''}
                    </td>
                    <td class="p-2.5 mono text-xs text-slate-400">${graphText(t.source_file_id || '-')}</td>
                    <td class="p-2.5 mono text-xs text-blue-400">${t.confidence ? (t.confidence * 100).toFixed(0) + '%' : '-'}</td>
                </tr>
            `).join('');

            const leadsCards = leads.map(l => `
                <div class="p-3 bg-[#181818] border border-[#2a2a2a]">
                    <div class="flex items-center justify-between mb-1">
                        <span class="font-bold text-xs text-white">${graphText(l.entity_label || l.entity_id)}</span>
                        <span class="badge-custom text-[10px] bg-blue-900/40 text-blue-300 uppercase">${graphText(l.entity_type || 'entity')}</span>
                    </div>
                    <p class="text-xs text-slate-300 leading-relaxed">${graphText(l.suggestion || 'Review entity records.')}</p>
                    <div class="text-[10px] mono text-amber-400 mt-1.5">${graphText([l.priority && l.priority + ' priority', l.feasibility === 'limited' ? 'Some cited records unavailable' : '', ...(l.claim_ids || [])].filter(Boolean).join(' · '))}</div>
                </div>
            `).join('');

            previewEl.innerHTML = `
                ${report.analysis_status === 'partial' ? '<p class="text-amber-400">Partial report · Incomplete checks remain unverified</p>' : ''}
                <!-- Action Toolbar -->
                <div class="bg-[#151a22] border border-[#2a2a2a] p-4 flex flex-wrap items-center justify-between gap-3 shadow-lg">
                    <div>
                        <div class="text-[10px] font-black tracking-widest uppercase text-emerald-400 flex items-center gap-1.5">
                            <i data-lucide="shield-check" class="w-3.5 h-3.5 text-emerald-400"></i>
                            <span>${report.analysis_status === 'partial' ? 'Incomplete investigation' : 'Forensic investigation'}</span>
                        </div>
                        <h2 class="text-base font-extrabold text-white mt-0.5">Forensic Investigation Report</h2>
                        <p class="mono text-xs text-slate-400">Case: ${graphText(report.case_name || activeCaseId)} (${report.case_id || activeCaseId}) · Generated: ${report.generated_at || 'Just now'}</p>
                    </div>
                    <div class="flex items-center space-x-2">
                        <button onclick="downloadCourtReport('txt')" class="btn-custom g text-xs py-2 px-3 flex items-center space-x-1.5">
                            <i data-lucide="download" class="w-3.5 h-3.5"></i>
                            <span>Download Sealed Report (.txt)</span>
                        </button>
                        <button onclick="printCourtReport()" class="btn-custom b text-xs py-2 px-3 flex items-center space-x-1.5">
                            <i data-lucide="printer" class="w-3.5 h-3.5"></i>
                            <span>Print / Save PDF</span>
                        </button>
                    </div>
                </div>

                <!-- Executive Metrics Grid -->
                <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
                    <div class="card p-4 bg-[#121212] border border-[#2a2a2a]">
                        <div class="text-xs text-slate-400 uppercase font-bold tracking-wide">Evidence Sealed</div>
                        <div class="text-2xl font-black text-white mt-1">${s.total_evidence_files ?? evidence.length}</div>
                        <div class="text-[11px] mono text-emerald-400 mt-1">${s.verified_files ?? 0} Integrity verified · ${s.tampered_files ?? 0} Tampered</div>
                    </div>
                    <div class="card p-4 bg-[#121212] border border-[#2a2a2a]">
                        <div class="text-xs text-slate-400 uppercase font-bold tracking-wide">Extracted Claims</div>
                        <div class="text-2xl font-black text-blue-400 mt-1">${s.total_claims_extracted ?? timeline.length}</div>
                        <div class="text-[11px] mono text-slate-400 mt-1">${timeline.length} timestamped entries · ${s.material_incident_claims ?? 0} classified incident assertions</div>
                    </div>
                    <div class="card p-4 bg-[#121212] border border-[#2a2a2a]">
                        <div class="text-xs text-slate-400 uppercase font-bold tracking-wide">Disputes after review</div>
                        <div class="text-2xl font-black ${survived.length ? 'text-rose-400' : 'text-emerald-400'} mt-1">${s.contradictions_survived ?? survived.length}</div>
                        <div class="text-[11px] mono text-slate-400 mt-1">${s.contradictions_explained ?? dismissed.length} Dismissed by Skeptic</div>
                    </div>
                    <div class="card p-4 bg-[#121212] border border-[#2a2a2a]">
                        <div class="text-xs text-slate-400 uppercase font-bold tracking-wide">Cross-Referenced Entities</div>
                        <div class="text-2xl font-black text-amber-400 mt-1">${s.total_entities_identified ?? eg.total_entities ?? 0}</div>
                        <div class="text-[11px] mono text-slate-400 mt-1">${eg.total_connections ?? 0} Network connections</div>
                    </div>
                </div>

                <label class="block text-xs text-slate-300">Investigation objective
                    <select class="bg-slate-900 text-white p-2" onchange="setReportObjective(this.value)">
                        <option value="">General review</option>
                        <option value="chronology" ${reportObjective === 'chronology' ? 'selected' : ''}>Establish chronology</option>
                        <option value="identity" ${reportObjective === 'identity' ? 'selected' : ''}>Resolve identity</option>
                        <option value="evidence_recovery" ${reportObjective === 'evidence_recovery' ? 'selected' : ''}>Locate missing evidence</option>
                    </select>
                </label>
                ${coverageRows ? `<div id="comparison-coverage" class="card p-4 bg-[#121212] border border-[#2a2a2a]">
                    <h3 class="text-sm font-bold text-white mb-2">Claim comparison coverage</h3>
                    <ul class="text-xs text-slate-300 space-y-1">${coverageRows}</ul>
                </div>` : ''}
                ${evidenceNotes}
                <!-- Section 1: Chain of Custody & Evidence Inventory -->
                <div class="card p-5 bg-[#121212] border border-[#2a2a2a]">
                    <div class="flex items-center justify-between mb-3 border-b border-[#222] pb-2">
                        <h3 class="text-sm font-extrabold text-white flex items-center gap-2">
                            <i data-lucide="shield-check" class="w-4 h-4 text-emerald-400"></i>
                            <span>Section 1 — Chain of Custody & Evidence Inventory</span>
                        </h3>
                        <span class="mono text-[11px] text-slate-400">${evidence.length} File(s) Sealed in Vault</span>
                    </div>
                    <div class="overflow-x-auto">
                        <table class="w-full text-left text-xs border-collapse">
                            <thead>
                                <tr class="text-slate-400 uppercase text-[10px] tracking-wider border-b border-[#222]">
                                    <th class="p-3">File ID</th>
                                    <th class="p-3">Filename</th>
                                    <th class="p-3">Custody Status</th>
                                    <th class="p-3">SHA-256 Digest</th>
                                    <th class="p-3">Ledger #</th>
                                    <th class="p-3">Uploaded At</th>
                                </tr>
                            </thead>
                            <tbody>
                                ${evidenceRows || '<tr><td colspan="6" class="p-3 text-center text-slate-400">No evidence items in case.</td></tr>'}
                            </tbody>
                        </table>
                    </div>
                </div>

                <!-- Section 2: Survived Contradictions -->
                <div class="card p-5 bg-[#121212] border border-[#2a2a2a]">
                    <div class="flex items-center justify-between mb-3 border-b border-[#222] pb-2">
                        <h3 class="text-sm font-extrabold text-white flex items-center gap-2">
                            <i data-lucide="alert-triangle" class="w-4 h-4 text-rose-400"></i>
                            <span>Section 2 — Survived Contradictions & Conflict Findings</span>
                        </h3>
                        <span class="badge-custom err text-[10px] font-bold">${survived.length} Disputed findings</span>
                    </div>
                    <div class="space-y-3">
                        ${survivedCards}
                    </div>
                </div>

                <!-- Section 3: Verified Timeline -->
                <div class="card p-5 bg-[#121212] border border-[#2a2a2a]">
                    <div class="flex items-center justify-between mb-3 border-b border-[#222] pb-2">
                        <h3 class="text-sm font-extrabold text-white flex items-center gap-2">
                            <i data-lucide="clock" class="w-4 h-4 text-blue-400"></i>
                            <span>Section 3 — Reported Timeline</span>
                        </h3>
                        <span class="mono text-[11px] text-slate-400">${timeline.length} Total Events</span>
                    </div>
                    <div class="overflow-x-auto">
                        <table class="w-full text-left text-xs border-collapse">
                            <thead>
                                <tr class="text-slate-400 uppercase text-[10px] tracking-wider border-b border-[#222]">
                                    <th class="p-2.5">Recorded Time</th>
                                    <th class="p-2.5">Reported claim</th>
                                    <th class="p-2.5">Source Evidence</th>
                                    <th class="p-2.5">Confidence</th>
                                </tr>
                            </thead>
                            <tbody>
                                ${timelineRows || '<tr><td colspan="4" class="p-3 text-center text-slate-400">No timestamped events found.</td></tr>'}
                            </tbody>
                        </table>
                    </div>
                </div>

                <!-- Section 4: Key Entities & Investigation Leads -->
                ${leads.length ? `
                <div class="card p-5 bg-[#121212] border border-[#2a2a2a]">
                    <div class="flex items-center justify-between mb-3 border-b border-[#222] pb-2">
                        <h3 class="text-sm font-extrabold text-white flex items-center gap-2">
                            <i data-lucide="sparkles" class="w-4 h-4 text-amber-400"></i>
                            <span>Section 4 — AI Investigation Leads & Central Entities</span>
                        </h3>
                    </div>
                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        ${leadsCards}
                    </div>
                </div>
                ` : ''}

                <!-- Section 5: Cryptographic Hash Seal -->
                <div class="card p-5 bg-gradient-to-r from-emerald-950/20 via-[#121212] to-[#121212] border-2 border-emerald-600/40">
                    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                        <div class="space-y-1">
                            <div class="flex items-center space-x-2">
                                <i data-lucide="check-check" class="w-5 h-5 text-emerald-400"></i>
                                <span class="text-sm font-extrabold text-emerald-300">CRYPTOGRAPHIC TAMPER-EVIDENT REPORT SEAL</span>
                            </div>
                            <div class="mono text-xs text-slate-300 break-all select-all font-bold">
                                SHA-256: <span class="text-emerald-400">${graphText(report.report_hash_sha256 || 'N/A')}</span>
                            </div>
                            <p class="text-[11px] text-slate-400">
                                This digest covers the structured report data before formatting. The text and PDF exports have different file hashes.
                            </p>
                        </div>
                        <div class="shrink-0 flex items-center space-x-2">
                            <button onclick="downloadCourtReport('txt')" class="btn-custom g text-xs py-2 px-3 shadow-lg shadow-emerald-950/50">
                                Download .txt
                            </button>
                            <button onclick="printCourtReport()" class="btn-custom b text-xs py-2 px-3">
                                Print PDF
                            </button>
                        </div>
                    </div>
                </div>
            `;

            if (window.lucide) lucide.createIcons();
        }

        window.downloadCourtReport = async function (format = 'txt') {
            try {
                const path = reportRoute('report/download');
                const res = await apiFetch(path);
                if (path !== reportRoute('report/download')) return;
                if (res.ok) {
                    const blob = await res.blob();
                    if (path !== reportRoute('report/download')) return;
                    const url = window.URL.createObjectURL(blob);
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = `court_report_${activeCaseId}.txt`;
                    document.body.appendChild(a);
                    a.click();
                    a.remove();
                    window.URL.revokeObjectURL(url);
                    if (typeof window.showToast === 'function') {
                        window.showToast('Court report downloaded with SHA-256 seal!', 'success');
                    }
                    const dialog = document.getElementById('report-dialog');
                    if (dialog && dialog.open) dialog.close();
                    return;
                }
            } catch (e) {
                console.warn("[Chitragupta Bridge] Report download failed:", e);
            }
            window.showToast?.('Unable to download court report.', 'error');
        };

        window.printCourtReport = function () {
            const previewEl = document.getElementById('court-report-preview');
            if (!previewEl) {
                if (typeof window.showToast === 'function') {
                    window.showToast('Please generate the court report first.', 'info');
                }
                return;
            }

            const printWin = window.open('', '_blank', 'width=900,height=800');
            if (!printWin) {
                window.print();
                return;
            }

            printWin.document.write(`
                <!DOCTYPE html>
                <html>
                <head>
                    <title>CHITRAGUPTA AUTONOMOUS FORENSIC DOSSIER · ${activeCaseId}</title>
                    <style>
                        body { font-family: 'Helvetica Neue', Arial, sans-serif; color: #111; margin: 30px; font-size: 12px; line-height: 1.5; }
                        h1 { font-size: 18px; margin: 0 0 4px; text-transform: uppercase; border-bottom: 2px solid #000; padding-bottom: 6px; }
                        h2 { font-size: 14px; margin: 20px 0 8px; border-bottom: 1px solid #ccc; padding-bottom: 4px; }
                        .mono { font-family: monospace; font-size: 11px; }
                        .badge { display: inline-block; padding: 2px 6px; font-size: 10px; font-weight: bold; border: 1px solid #000; }
                        table { width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 11px; }
                        th, td { border: 1px solid #ddd; padding: 6px; text-align: left; }
                        th { background: #f5f5f5; font-weight: bold; }
                        .card { border: 1px solid #ccc; padding: 10px; margin-bottom: 12px; }
                        @media print {
                            button, svg { display: none !important; }
                            body { overflow-wrap: anywhere; }
                            table { table-layout: fixed; }
                            tr, li { break-inside: avoid; }
                            h2, h3, summary { break-after: avoid; }
                        }
                    </style>
                </head>
                <body>
                    <div style="text-align: right; font-size: 10px; color: #666;">AUTONOMOUS EVIDENCE WORKSPACE · FOR INVESTIGATOR REVIEW</div>
                    <h1>CHITRAGUPTA · FORENSIC INVESTIGATION REPORT</h1>
                    ${previewEl.innerHTML}
                </body>
                </html>
            `);
            printWin.document.close();
            printWin.document.querySelectorAll('details').forEach(el => { el.open = true; });
            printWin.focus();
            setTimeout(() => {
                printWin.print();
            }, 300);
        };

        // --- Hook Report Generation & Download ---
        function hookReportGeneration() {
            window.generateReportPDF = async function () {
                const msgEl = document.getElementById('report-status-msg');
                if (msgEl) msgEl.textContent = "Compiling tamper-evident report from ledger...";

                const report = await loadReport();
                if (!report) {
                    window.showToast?.(msgEl?.textContent || 'Court report unavailable.', 'error');
                    return;
                }

                if (msgEl) msgEl.textContent = "";

                const dialog = document.getElementById('report-dialog');
                if (dialog) dialog.showModal();

                if (typeof window.showToast === 'function') {
                    window.showToast('Investigation report generated.', 'success');
                }
            };

            const downloadBtn = document.querySelector('#report-dialog button.btn-custom.g');
            if (downloadBtn) {
                downloadBtn.onclick = function (e) {
                    if (e) e.preventDefault();
                    window.downloadCourtReport('txt');
                };
            }

            // Hook navigation tab switch with guaranteed view switching and data refresh
            const origSwitchNavTab = window.switchNavTab;
            window.switchNavTab = function (viewKey) {
                if (typeof origSwitchNavTab === 'function') {
                    try { origSwitchNavTab(viewKey); } catch (_) {}
                }
                // Guaranteed DOM view switch
                document.querySelectorAll('.nav-btn').forEach(btn => {
                    btn.setAttribute('aria-current', btn.dataset.v === viewKey);
                });
                document.querySelectorAll('.view-content').forEach(view => {
                    view.classList.toggle('on', view.id === `v-${viewKey}`);
                });
                if (window.lucide) lucide.createIcons();

                // Trigger view data refresh
                if (viewKey === 'rp') loadReport();
                if (viewKey === 'tl') loadTimeline('utc');
                if (viewKey === 'cf') loadFlags();
                if (viewKey === 'gr') {
                    loadGraph();
                    if (typeof window.setGraphMode === 'function') {
                        window.setGraphMode(window.graphMode || '3d');
                    }
                }
                if (viewKey === 'au') loadAudit();
                if (viewKey === 'ev') loadEvidence();
            };

            // Attach explicit click listener to every nav button
            document.querySelectorAll('.nav-btn').forEach(btn => {
                const vk = btn.dataset.v;
                if (vk) {
                    btn.addEventListener('click', (e) => {
                        if (e) e.preventDefault();
                        window.switchNavTab(vk);
                    });
                }
            });
        }

        // --- Hook Logout ---
        function hookLogout() {
            window.handleLogout = function () {
                sessionStorage.removeItem('chitragupta_token');
                sessionStorage.removeItem('chitragupta_user');
                sessionStorage.removeItem('chitragupta_role');
                sessionStorage.removeItem('chitragupta_case_id');
                window.location.href = 'index.html';
            };
        }

        // Initialize when DOM ready - use load event to run AFTER inline script
        if (document.readyState === 'complete') {
            setTimeout(initDashboard, 0);
        } else {
            window.addEventListener('load', initDashboard);
        }
    }
})();
