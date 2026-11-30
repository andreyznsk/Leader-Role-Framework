# Agent Mission Control

Open `http://localhost:8090/ui/agents` when Memory runs with profile `ollama`.
Set `APP_MISSION_CONTROL_REPORTER_TOKEN` in the Memory service environment and
`AMC_TOKEN` in the delivery worker environment to the same randomly generated
secret. With no configured token, ingest returns 401. The browser UI and read
API require a direct loopback connection and a loopback Host header. Browser
mutations also require a same-origin Origin header. Keep the local UI routes
off reverse proxies that connect to Memory over loopback.

## Qwen Code

Run `python3 agent-integrations/qwen-code/install.py preview`, then
`python3 agent-integrations/qwen-code/install.py install` to opt in globally.
The installer appends the AMC hooks and backs up existing settings. Use
`uninstall` to remove the AMC entries. Use the same checkout for uninstall.
`--settings /path/to/settings.json` targets an isolated configuration.

The adapter consumes SessionStart, UserPromptSubmit, PostToolUse, Stop and
SessionEnd. Each prompt starts a new run. Stop records STOPPED with unknown
outcome. A Qwen SessionStart following an observed SessionEnd opens a new
telemetry session. On Qwen Code 0.29.1, an isolated headless smoke
observed SessionStart, UserPromptSubmit and Stop. That invocation did not
emit SessionEnd. PostToolUse, interactive closure and permission/question
events were not exercised in that smoke. Plain CLI hooks do not report
heartbeat or automatic human questions. Metadata-only is the default. Install with `--capture-content` to
opt in to the redacted submitted prompt and final response. Redaction covers
common credential forms. Use metadata-only for sessions containing sensitive
content that pattern-based redaction may miss.

Run a delivery worker separately from Qwen, for example from a user scheduler
every two seconds. Configure `AMC_ENDPOINT=http://127.0.0.1:8090/api/agents/events`
and supply `AMC_TOKEN` from a private environment file. The worker command is
`/absolute/path/agent-integrations/agent-reporter.py flush`. Without an
endpoint override the worker targets loopback port 8082. The hook writes to
the private SQLite spool at `~/.local/state/leaderos-amc`. The worker keeps
event IDs stable and retries each session in order. After seven days without
delivery, it abandons that session's queued events. Use a fresh session after
that boundary. A full spool rejects new events without advancing sequence.

## Manual CLI and IDEA

IntelliJ IDEA 2025.3.4 has JetBrains AI Assistant 253.32098.66 and GigaCode
25.11.671 installed in the inspected environment. Outbound lifecycle hooks for
those plugin versions have not been confirmed. Use the same manual reporter
for either plugin and for general-purpose CLI clients.

Generate fresh session and run IDs per window and request. Send one JSON
object per invocation to `agent-reporter.py manual`. For example:

```sh
printf '%s\n' '{"sessionId":"ide-demo-001","eventType":"SESSION_START","payload":{"agentType":"idea-manual","project":"demo","workspaceId":"demo-workspace","heartbeatSupported":false}}' |
  agent-integrations/agent-reporter.py manual
printf '%s\n' '{"sessionId":"ide-demo-001","runId":"ide-demo-run-001","eventType":"TASK_START","payload":{"prompt":"Check the build"}}' |
  agent-integrations/agent-reporter.py manual --capture-content
printf '%s\n' '{"sessionId":"ide-demo-001","runId":"ide-demo-run-001","eventType":"TASK_COMPLETE","payload":{"summary":"Build passed","checks":"Maven test, reported by agent","nextAction":"Review changes","resumeContext":"Review the build output before merge"}}' |
  agent-integrations/agent-reporter.py manual --capture-content
printf '%s\n' '{"sessionId":"ide-demo-001","eventType":"SESSION_END","payload":{}}' |
  agent-integrations/agent-reporter.py manual
```

Use ACTION_REQUIRED with a question, then TASK_RESUME with the same run ID
when the user explicitly continues that run. Use TASK_STOPPED if completion
cannot be established. Optional TASK_COMPLETE fields include goal, completed
work, reported checks, unresolved issues, next action and resume context.
See [schema v1](schemas/agent-event.json) and [event fixtures](fixtures).

## Storage and retention

Sequence starts at 1. PostgreSQL serializes updates per session. A gap
returns `409 SEQUENCE_GAP` with the next expected sequence. An identical
replay returns 200 and a conflicting event ID returns 409. Retention defaults
to 30 days for closed sessions whose runs are all terminal. The cleanup
removes run and payload data and keeps replay fingerprints and identifiers.
Use `app.mission-control.retention-days` to change the interval.
