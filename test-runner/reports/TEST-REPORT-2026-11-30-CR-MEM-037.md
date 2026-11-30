# AMC verification — 2026-11-30

CR-MEM-037 and CR-ARCH-008, branch `feature/MEM-037-2026-11-28`. PostgreSQL
was the designated `leader_framework` test database. Memory ran with the
`ollama` profile. The test process used loopback port 18083 and isolated
workspace and inbox directories.

| Check | Result | Evidence |
|---|---|---|
| Build | PASS | Repository runner `bash test-runner/build.sh --service JavaMemoryService` and offline reactor packaging. |
| Maven regression | PASS with exclusions | 16 common and 173 Memory tests passed. Four cases in `TaskJiraControllerTest` and `TaskJiraUiTest` could not bind port 19997 because the Jira stub occupied it. |
| PostgreSQL and HTTP | PASS | Flyway saw schema V24. Five concurrent sessions sharing a project, identical replay, conflicts, gap retry, heartbeat stale/recovery, hook-only unknown, waiting/resume, acknowledge and terminal history, auth, cross-origin checks and fixed/chunked body limits passed. |
| Shutdown and restart | PASS | All five run states and the event timeline survived Memory restart. |
| Chromium | PASS | Five rows, filters, literal HTML text, timeline, acknowledge and polling recovery passed. |
| Reporter tests | PASS | Redaction, private spool, metadata-only mode and 503 retry with stable IDs and FIFO order. |
| Native Qwen → Memory | PASS with limits | Qwen Code 0.29.1 was run with a temporary profile and loopback synthetic model. SessionStart, UserPromptSubmit and Stop produced a Memory run with a response and STOPPED outcome. The Agents page returned 200. Headless Qwen did not emit SessionEnd. |
| Legacy paths | PASS with limits | Today, Intake and Agent Workspace routes returned 200. Relevant Maven tests passed. A live MCP proposal → Intake apply and a live Workspace console interaction were outside the executed smoke. |
| IDEA | Manual fallback | Installed versions are recorded in the integration README. Native outbound hooks are unverified. |
| Wider matrix | Pending | Clean database migration, automated retention/purge assertions, native Qwen PostToolUse and interactive SessionEnd, and permission/question hook evidence. |

The named `e2e-test-runner` skill was unavailable. The repository's
`test-runner` scripts and E2E scenarios were used in its place.

Fixture cleanup removed 57 events, 17 runs and 17 sessions identified by the
test markers. Existing operational records were outside the cleanup.

## Follow-up: local Qwen setup

The user verified the dashboard. Local Qwen hooks were configured for port 8090 with content capture; synthetic hook events reached Memory with prompt and response. Ingest now accepts requests without a token and hooks trigger background delivery. Reporter tests pass. A fresh Maven run reported 173 passing Memory tests and four Jira tests blocked by port 19997 already in use. Clean migration, retention and remaining provider checks above are still pending.
