(() => {
    const form = document.querySelector('#agent-filters');
    const rows = document.querySelector('#agent-runs tbody');
    const message = document.querySelector('#agents-message');
    const previous = document.querySelector('#agents-prev');
    const next = document.querySelector('#agents-next');
    const sort = document.querySelector('#agents-sort');
    const direction = document.querySelector('#agents-direction');
    const group = document.querySelector('#agents-group');
    const clear = document.querySelector('#agents-clear');
    const dialog = document.querySelector('#agents-clear-dialog');
    const clearMessage = document.querySelector('#agents-clear-message');
    const runRows = new Map();
    const groupRows = new Map();
    const sessionRows = new Map();
    const expandedSessions = new Set();
    const collapsedGroups = new Set();
    const expandedRuns = new Set();
    let grouped = false;
    let clearSnapshot;
    let filters = new URLSearchParams();
    let page = 0;
    let failures = 0;
    let generation = 0;
    let timer;

    function element(tag, text, classes) {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        if (classes) node.className = classes;
        return node;
    }

    function button(label, action) {
        const node = element('button', label, 'btn btn-sm btn-outline-secondary');
        node.type = 'button';
        node.addEventListener('click', action);
        return node;
    }

    async function request(path, method = 'GET') {
        const response = await fetch(path, {method, cache: 'no-store', signal: AbortSignal.timeout(4500)});
        if (!response.ok) throw new Error(response.status);
        return response.status === 204 ? undefined : response.json();
    }

    function localTime(value) {
        return value ? new Date(value).toLocaleString() : '—';
    }

    function elapsed(run) {
        const seconds = Math.floor(Math.max(0, (run.endedAt ? Date.parse(run.endedAt) : Date.now())
            - Date.parse(run.startedAt)) / 1000);
        const hours = Math.floor(seconds / 3600);
        return (hours ? hours + 'h ' : '') + Math.floor(seconds % 3600 / 60) + 'm ' + seconds % 60 + 's';
    }

    async function timeline(runId, panel, pageNumber, append) {
        const path = '/api/agents/runs/' + encodeURIComponent(runId) + '/events';
        try {
            const data = await request(path + '?page=' + pageNumber);
            const list = append ? panel.querySelector('ol') : element('ol', undefined, 'mb-2');
            for (const event of data.items) {
                const entry = element('li', localTime(event.occurredAt) + ' · ' + event.eventType);
                if (Object.keys(event.payload).length) {
                    entry.append(element('pre', JSON.stringify(event.payload, null, 2), 'text-wrap text-break mb-2'));
                }
                list.append(entry);
            }
            panel.replaceChildren(list);
            if (data.hasMore) panel.append(button('More events', click => {
                click.currentTarget.disabled = true;
                timeline(runId, panel, pageNumber + 1, true);
            }));
        } catch {
            panel.replaceChildren(element('p', 'Timeline unavailable.'),
                button('Retry timeline', () => timeline(runId, panel, 0, false)));
        }
    }

    function showResult(id, result) {
        const [preview, toggle] = result.children;
        const expanded = expandedRuns.has(id);
        preview.dataset.expanded = expanded;
        toggle.hidden = !expanded && preview.scrollHeight <= preview.clientHeight;
        toggle.textContent = expanded ? '▴' : '▾';
        toggle.setAttribute('aria-expanded', String(expanded));
        toggle.setAttribute('aria-label', expanded ? 'Collapse result' : 'Expand result');
    }

    const resizeResults = new ResizeObserver(entries => {
        for (const {target} of entries) {
            if (target.offsetWidth) showResult(target.closest('tr').dataset.runId, target.parentElement);
        }
    });

    function renderRun(run) {
        const id = run.runId;
        let row = runRows.get(id);
        if (!row) {
            row = element('tr');
            row.dataset.runId = id;
            for (let i = 0; i < 6; i++) row.append(element('td', undefined, 'text-break'));
            const details = element('details');
            const panel = element('div');
            details.append(element('summary', 'Timeline'), panel);
            details.addEventListener('toggle', () => {
                if (details.open) {
                    timeline(id, panel, 0, false);
                }
            });
            row.cells[5].append(details, element('div', undefined, 'd-flex flex-wrap gap-1 mt-1'));
            const preview = element('div', undefined, 'agent-result');
            preview.id = 'agent-result-' + id;
            const toggle = button('', () => {
                if (!expandedRuns.delete(id)) expandedRuns.add(id);
                showResult(id, row.cells[4]);
            });
            toggle.setAttribute('aria-controls', preview.id);
            toggle.hidden = true;
            row.cells[4].append(preview, toggle);
            resizeResults.observe(preview);
            runRows.set(id, row);
        }
        const [project, start, prompt, state, result, review] = row.cells;
        project.replaceChildren(element('strong', run.project),
            element('div', [run.agentType, run.branch].filter(Boolean).join(' · '), 'text-muted small'));
        start.replaceChildren(element('div', localTime(run.startedAt)),
            element('div', elapsed(run), 'text-muted small'));
        prompt.textContent = run.initialPrompt ?? 'Prompt unavailable';
        state.replaceChildren(element('strong', run.status),
            element('div', 'Last activity ' + localTime(run.updatedAt), 'text-muted small'));
        if (run.lastActivity) state.append(element('div', run.lastActivity));
        if (run.connectivity === 'STALE') {
            state.append(element('div', 'Heartbeat stale', 'text-warning small'));
        } else if (run.connectivity === 'UNKNOWN') {
            state.append(element('div', 'Liveness unknown', 'text-muted small'));
        }
        const active = run.status === 'RUNNING' || run.status === 'WAITING';
        const unavailable = ['STOPPED', 'INTERRUPTED'].includes(run.status) ? 'Outcome unknown' : 'Summary unavailable';
        const preview = result.firstElementChild;
        preview.replaceChildren(element('div', run.summary ?? (active ? '—' : unavailable)));
        if (run.summary && ['STOPPED', 'INTERRUPTED'].includes(run.status)) {
            preview.append(element('div', 'Outcome unknown', 'text-muted small'));
        }
        if (run.nextAction) preview.append(element('div', run.nextAction, 'mt-1'));
        const actions = review.lastElementChild;
        const actionState = JSON.stringify([run.acknowledgedAt, active, run.status, run.resumeContext]);
        if (actions.dataset.state === actionState) return row;
        actions.dataset.state = actionState;
        actions.replaceChildren();
        if (run.resumeContext) actions.append(button('Copy Resume Context', async () => {
            try {
                await navigator.clipboard.writeText(run.resumeContext);
                message.textContent = 'Resume context copied.';
            } catch {
                message.textContent = 'Clipboard unavailable. Resume context is in the timeline.';
            }
        }));
        if (run.acknowledgedAt) actions.append(element('span', 'Acknowledged', 'small text-muted'));
        else if (run.status !== 'RUNNING') actions.append(button('Acknowledge', async click => {
            const target = click.currentTarget;
            target.disabled = true;
            try {
                await request('/api/agents/runs/' + encodeURIComponent(id) + '/acknowledge', 'POST');
                refresh();
            } catch {
                target.disabled = false;
                message.textContent = 'Could not acknowledge the run.';
            }
        }));
        return row;
    }

    function renderSession(session) {
        const id = session.sessionId;
        let header = sessionRows.get(id);
        if (!header) {
            header = element('tr');
            header.dataset.sessionId = id;
            const cell = element('th');
            cell.colSpan = 6;
            const toggle = button('', () => {
                if (!expandedSessions.delete(id)) expandedSessions.add(id);
                header.update();
            });
            toggle.className = 'agent-session-toggle';
            header.update = () => {
                const expanded = expandedSessions.has(id);
                toggle.setAttribute('aria-expanded', String(expanded));
                toggle.replaceChildren(
                    element('span', (expanded ? '▾ ' : '▸ ') + header.project),
                    element('span', header.agentType),
                    element('span', localTime(header.startedAt)),
                    element('strong', header.status));
                header.sessionRuns.forEach(row => { row.hidden = header.hidden || !expanded; });
            };
            cell.append(toggle);
            header.append(cell);
            sessionRows.set(id, header);
        }
        const latest = session.runs.reduce((a, b) => Date.parse(a.startedAt) >= Date.parse(b.startedAt) ? a : b);
        header.project = latest.project ?? 'No project';
        header.agentType = latest.agentType ?? '—';
        header.startedAt = latest.sessionStartedAt ?? Math.min(...session.runs.map(run => Date.parse(run.startedAt)));
        header.status = latest.status;
        header.hidden = false;
        header.sessionRuns = session.runs.map(renderRun);
        header.update();
        return header;
    }

    function renderGroup(project) {
        let header = groupRows.get(project.key);
        if (!header) {
            header = element('tr');
            const cell = element('th');
            cell.colSpan = 6;
            const toggle = button('', () => {
                if (!collapsedGroups.delete(project.key)) collapsedGroups.add(project.key);
                update();
            });
            const update = () => {
                const expanded = !collapsedGroups.has(project.key);
                toggle.setAttribute('aria-expanded', String(expanded));
                header.sessions.forEach(session => {
                    session.hidden = !expanded;
                    session.update();
                });
            };
            header.update = update;
            cell.append(toggle);
            header.append(cell);
            groupRows.set(project.key, header);
        }
        header.firstElementChild.firstElementChild.textContent = project.project ?? 'No project';
        // The server returns whole projects, so their sessions cannot span pages.
        const sessions = new Map();
        for (const run of project.runs) {
            if (!sessions.has(run.sessionId)) sessions.set(run.sessionId, {sessionId: run.sessionId, runs: []});
            sessions.get(run.sessionId).runs.push(run);
        }
        header.sessions = [...sessions.values()].map(renderSession);
        header.update();
        return [header, ...header.sessions.flatMap(session => [session, ...session.sessionRuns])];
    }

    function render(items) {
        const oldRows = new Set(rows.children);
        const ordered = grouped ? items.flatMap(renderGroup) : items.flatMap(item => {
            const session = renderSession(item);
            return [session, ...session.sessionRuns];
        });
        for (const row of ordered) oldRows.delete(row);
        for (const row of oldRows) {
            if (row.dataset.runId) {
                resizeResults.unobserve(row.cells[4].firstElementChild);
                runRows.delete(row.dataset.runId);
            }
            if (row.dataset.sessionId) sessionRows.delete(row.dataset.sessionId);
            row.remove();
        }
        const presentGroups = new Set(grouped ? items.map(item => item.key) : []);
        for (const key of groupRows.keys()) if (!presentGroups.has(key)) groupRows.delete(key);
        // Reordering a focused row can blur its button even if the DOM node is reused.
        const focused = rows.contains(document.activeElement) ? document.activeElement : null;
        ordered.forEach((row, index) => {
            if (rows.children[index] !== row) rows.insertBefore(row, rows.children[index] ?? null);
            if (row.dataset.runId && !row.hidden) showResult(row.dataset.runId, row.cells[4]);
        });
        if (focused?.isConnected && document.activeElement !== focused) focused.focus({preventScroll: true});
    }

    async function refresh() {
        clearTimeout(timer);
        const current = ++generation;
        const params = new URLSearchParams(filters);
        params.set('page', page);
        params.set('amc', 'true');
        params.set('grouped', grouped);
        params.set('bySession', 'true');
        params.set('sort', sort.value);
        params.set('direction', direction.value);
        try {
            const [data, counts] = await Promise.all([
                request('/api/agents/runs?' + params), request('/api/agents/counts?amc=true')
            ]);
            if (current !== generation) return;
            if (!data.items.length && page > 0) {
                page = 0;
                return refresh();
            }
            render(data.items);
            document.querySelectorAll('[data-agent-count]').forEach(node => {
                node.textContent = counts[node.dataset.agentCount];
            });
            const badge = document.querySelector('[data-badge="actionableAgents"]');
            badge.textContent = counts.actionable || '';
            badge.style.display = counts.actionable ? '' : 'none';
            previous.disabled = page === 0;
            next.disabled = !data.hasMore;
            if (failures || !data.items.length || message.textContent.startsWith('Loading')) {
                message.textContent = data.items.length ? '' : 'No runs match these filters.';
            } else if (message.textContent === 'No runs match these filters.') {
                message.textContent = '';
            }
            failures = 0;
        } catch (error) {
            if (current !== generation) return;
            failures++;
            message.textContent = error.message === '400' ? 'Check the run filters.'
                : 'Connection unavailable. Showing the last successful update.';
        } finally {
            if (current === generation) timer = setTimeout(refresh, Math.min(30000, 5000 * 2 ** failures));
        }
    }

    form.addEventListener('submit', event => {
        event.preventDefault();
        filters = new URLSearchParams(new FormData(form));
        page = 0;
        message.textContent = 'Loading agent runs…';
        refresh();
    });
    function changeOrder() {
        direction.disabled = !sort.value;
        page = 0;
        refresh();
    }

    sort.addEventListener('change', changeOrder);
    direction.addEventListener('change', changeOrder);
    group.addEventListener('click', () => {
        grouped = !grouped;
        group.setAttribute('aria-pressed', String(grouped));
        changeOrder();
    });

    clear.addEventListener('click', async () => {
        clear.disabled = true;
        clearMessage.textContent = '';
        try {
            clearSnapshot ??= await request('/api/agents/clear/preview', 'POST');
            const {count} = clearSnapshot;
            if (!count) {
                clearSnapshot = undefined;
                clearMessage.textContent = 'No completed runs to clear.';
                clear.disabled = false;
                return;
            }
            document.querySelector('#agents-clear-scope').textContent =
                `Clear ${count} completed ${count === 1 ? 'run' : 'runs'} from AMC across all projects and pages?`;
            dialog.returnValue = 'cancel';
            dialog.showModal();
        } catch {
            clearMessage.textContent = 'Could not preview the runs. Try again.';
            clear.disabled = false;
        }
    });

    dialog.addEventListener('close', async () => {
        try {
            if (dialog.returnValue === 'confirm') {
                const result = await request('/api/agents/clear/' + clearSnapshot.snapshotId, 'POST');
                clearMessage.textContent = `Cleared ${result.hiddenCount} completed runs.`;
                page = 0;
                refresh();
            }
            clearSnapshot = undefined;
        } catch (error) {
            if (error.message === '404') clearSnapshot = undefined;
            clearMessage.textContent = 'Could not clear completed runs. Try again.';
        } finally {
            clear.disabled = false;
            clear.focus();
        }
    });

    previous.addEventListener('click', () => { page--; refresh(); });
    next.addEventListener('click', () => { page++; refresh(); });
    refresh();
})();
