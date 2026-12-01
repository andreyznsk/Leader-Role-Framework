# CR-ARCH-009 verification — 2026-12-01

Memory ran with the `local` and `ollama` profiles against a disposable
PostgreSQL 15 database. Both HTTP listeners were bound to loopback. Native
agent tests used a temporary HOME and a synthetic loopback model.

| Check | Result | Evidence |
|---|---|---|
| Installer and reporter | PASS | 10 Python tests covered read-only commands, install consent, exact legacy Qwen migration, concurrent installs, custom hooks, corrupt configurations, rollback including concurrent external edits, endpoint validation, offline retry and metadata-only fixtures for all four providers. |
| Memory diagnostic | PASS | On ports 8082 and 8090, `doctor --test-event` delivered a fresh session, the runs API returned `COMPLETED` for its ID, and `/ui/agents` returned HTTP 200. |
| Native hooks | PASS | Qwen Code 0.29.1 and Claude Code 2.1.220 each delivered a `STOPPED` run with no captured summary on both Memory profiles. The Qwen launcher selected 0.25.1 under an empty HOME, so the smoke runner received the 0.29.1 executable explicitly. |
| Legacy Qwen installer | PASS | Native Qwen emitted start and stop events via the legacy hook configuration. The queued events flushed to Memory, which showed `STOPPED` and the opted-in synthetic summary. |
| AMC HTTP and restart | PASS | The AMC regression covered concurrent sessions, lifecycle, replay and sequence gaps, security, timeline and legacy UI routes. Run states and timeline persisted after Memory restarted. |
| AMC Chromium | PASS | One Playwright test covered five independent runs, escaped HTML, timeline, acknowledgement and polling recovery. |
| Codex CLI and OpenCode | Fixture coverage | Version discovery and fixture delivery passed for 0.171.0 and 1.14.33. Native lifecycle delivery remains unverified. |

The standalone `e2e-test-runner` skill was unavailable. The repository E2E
scenarios were executed directly. The disposable database and role were removed
after the run.
