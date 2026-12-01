# RFC: Universal Agent Hooks Installer
**Дата:** 2026-11-30
**Статус:** Proposed
**CR:** [CR-ARCH-009](../cr/2026-11-30_CR-ARCH-009-universal-agent-hooks-installer.md)
**Base:** master 7a35ea7; [AMC RFC](RFC-agent-mission-control.md)

## Scope
Single local installer for supported agents; existing Qwen install.py and reporter are baseline. No new service, database, orchestration or change to protocol v1.

## CLI contract
agent-integrations/install.sh detect | preview | install | status | doctor | update | uninstall
Provider selection --agent NAME (repeatable) or --all; mutation commands require explicit selection, no implicit install. --endpoint URL, --capture-content explicit opt-in, --dry-run, --non-interactive, isolated config/data roots for tests. Preview and detect/status are read-only. doctor is read-only unless --test-event explicitly set. Unknown or unsupported provider does not mutate configuration. Return nonzero for requested failed/unsupported operations; document partial success.

## Components
Python entrypoint, provider adapters (detect/version/capabilities/plan/apply/remove/normalize), common configuration transaction layer, installed runtime (reporter/schema/provider adapter files), ownership manifest and private backup. Use existing reporter queue, per-provider stable source identity, existing protocol and redaction. Qwen compatibility wrapper retained. Stable runtime outside repository checkout, suggested ~/.local/share/leaderos-amc; private config ~/.config/leaderos-amc; existing state ~/.local/state/leaderos-amc unchanged. Paths configurable and documented. Install runtime and configuration atomically per provider with rollback; update preserves user changes, never removes unrelated hooks; fail closed on configuration conflicts, fail open on telemetry failures.

## Provider matrix
Qwen Code: existing installer and observed 0.29.1 hooks. Claude Code, Codex CLI, OpenCode: validate current installed versions and official docs before mapping; use native supported mechanisms only, e.g. plugin if appropriate. IDEA/GigaCode: manual fallback until outbound lifecycle support verified. Record supported versions/events and unknowns. Missing or unsupported agents skipped with reason in --all. Stop/turn end is STOPPED unless explicit reliable outcome; no synthetic production success or heartbeat.

## Endpoint/security
Central endpoint, explicit config and AMC_ENDPOINT override; default http://127.0.0.1:8082/api/agents/events, document ollama port 8090. Current ingest is unauthenticated: loopback by default, remote only explicit trusted network opt-in and documented boundary. No embedded credentials, redirects, arbitrary config dumps or raw transcripts. Metadata-only default. Do not modify agent permissions. Offline setup permitted. Diagnostic test event requires explicit flag and isolated synthetic IDs. No operational writes to Memory.

## Acceptance and rollout
Isolated HOME tests, legacy Qwen migration, repeated install/update/uninstall, preservation of custom hooks and formatting where feasible, malformed config refusal, atomic rollback, concurrent writes, paths with spaces, endpoint precedence, runtime independence, offline spool, provider fixtures and real smoke when available. Record limitations and actual evidence. See CR for acceptance checklist. 

## Implementation
The installer pins the detected versions to the confirmed provider contracts
in the [integration guide](../../agent-integrations/README.md). Codex uses
the standalone JSON source and user review through `/hooks`. OpenCode v1
uses an auto-discovered local plugin and has an explicit session-end signal
on deletion. The reporter shares its queue and transport across providers
and preserves separate session identities. Removal is based on recorded
ownership and keeps the shared runtime and queue available for retry.

The [verification report](../../test-runner/reports/TEST-REPORT-2026-12-01-CR-ARCH-009.md)
records native Qwen and Claude delivery on both Memory profiles, AMC
regressions, and fixture coverage for Codex CLI and OpenCode.
