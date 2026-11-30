(() => {
    const form = document.querySelector('#agent-filters');
    const rows = document.querySelector('#agent-runs tbody');
    const message = document.querySelector('#agents-message');
    const previous = document.querySelector('#agents-prev');
    const next = document.querySelector('#agents-next');
    const runRows = new Map();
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
        result.replaceChildren(element('div', run.summary ?? (active ? '—' : unavailable)));
        if (run.summary && ['STOPPED', 'INTERRUPTED'].includes(run.status)) {
            result.append(element('div', 'Outcome unknown', 'text-muted small'));
        }
        if (run.nextAction) result.append(element('div', run.nextAction, 'mt-1'));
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

    async function refresh() {
        clearTimeout(timer);
        const current = ++generation;
        const params = new URLSearchParams(filters);
        params.set('page', page);
        try {
            const [data, counts] = await Promise.all([
                request('/api/agents/runs?' + params), request('/api/agents/counts')
            ]);
            if (current !== generation) return;
            const retained = new Set(data.items.map(run => run.runId));
            for (const [id, row] of runRows) {
                if (retained.has(id)) continue;
                row.remove();
                runRows.delete(id);
            }
            data.items.forEach((run, index) => {
                const row = renderRun(run);
                if (rows.children[index] !== row) rows.insertBefore(row, rows.children[index] ?? null);
            });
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
    previous.addEventListener('click', () => { page--; refresh(); });
    next.addEventListener('click', () => { page++; refresh(); });
    refresh();
})();
