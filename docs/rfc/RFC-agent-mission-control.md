# RFC: Agent Mission Control (AMC)
**Дата:** 2026-11-28
**Статус:** Proposed
**Связанные CR:** [CR-ARCH-008](../cr/2026-11-28_CR-ARCH-008-agent-lifecycle-protocol.md), [CR-MEM-037](../cr/2026-11-28_CR-MEM-037-agent-mission-control.md)

## Цель
После встречи за 30 секунд восстановить контекст пяти параллельных агентов в IDEA и CLI: проект, исходная цель, текущий статус, результат и необходимое действие. Не запускать и не контролировать исполнение агентов из AMC.
## Архитектура
```mermaid
flowchart LR
 Q[Qwen Code] --> H[Local hook adapters]
 I[IDEA Agent] --> H
 C[Other CLI] --> H
 H -->|stdin JSON normalized to HTTP| A[Memory REST events]
 A --> S[Lifecycle service]
 S --> P[(PostgreSQL memory)]
 P --> U[Agents UI polling]
```
JavaMemoryService :8082 owns telemetry; existing Agent Workspace remains launcher. No direct RAG writes, Kafka, new microservice or remote execution. Existing Intake Gateway remains mandatory for operational proposals.

## Model
Session = agent window/process, Run = one submitted request or explicitly correlated continuation, Event = immutable lifecycle fact. One row per run, never per project. Session may contain many runs. Distinguish observed execution from agent-reported task outcome and human acknowledgement. Multiple windows in same project must remain independent.
Session fields: sessionId, agentType, project, workspaceId (opaque), branch, startedAt, lastSeenAt, endedAt, heartbeatSupported. Run fields: runId, sessionId, initialPrompt, startedAt, updatedAt, endedAt, status, summary, lastActivity, nextAction, resumeContext, acknowledgedAt, optional taskId, result evidence. Event fields: eventId, schemaVersion, type, sessionId, runId (required for task events), sequence (monotonic per session), occurredAt, receivedAt, payload.
## Event contract v1
POST /api/agents/events, JSON, unauthenticated, bounded payload. The service port must be restricted to trusted clients by the deployment environment.
```json
{"schemaVersion":1,"eventId":"evt-001","eventType":"TASK_START","sessionId":"session-123","runId":"run-456","sequence":2,"timestamp":"2026-11-28T10:15:00+07:00","payload":{"prompt":"Обнови Spring Boot и проверь тесты"}}
```
SESSION_START payload: agentType (extensible string), project, workspaceId, branch optional, heartbeatSupported. TASK_START payload: prompt (sanitized), optional goal. TASK_PROGRESS: lastActivity. ACTION_REQUIRED: question, nextAction; TASK_RESUME: optional sanitized follow-up. TASK_COMPLETE: summary, nextAction, resumeContext, optional observed test results and artifact paths. TASK_FAILED: safe error summary. TASK_STOPPED: response finished, outcome unknown. TASK_CANCELLED: explicit cancellation. HEARTBEAT: session liveness, optional run ID. SESSION_END: session closure, not proof of task success.
Require unique eventId; same event replay returns success without mutation; conflicting reuse returns 409. Transactionally persist event and projection; serialize per session, handle out-of-order events by buffering/replaying sequence or explicitly rejecting gaps with retry; never regress a terminal run. Document selected algorithm and test. Unknown schema/type 400; oversize 413. Success 200/202 only after durable acceptance. UTC storage, local display.
## Lifecycle
SESSION_START -> IDLE; TASK_START -> RUNNING; ACTION_REQUIRED -> WAITING; TASK_RESUME -> RUNNING; TASK_COMPLETE -> COMPLETED; TASK_FAILED -> FAILED; TASK_STOPPED -> STOPPED (outcome unverified); TASK_CANCELLED -> CANCELLED. SESSION_END closes session and marks unfinished runs interrupted/unknown, not successful. STALE is connectivity overlay, only when heartbeat capability exists and configured TTL elapsed (suggest 120 s for 30 s heartbeat); restore on contact, never infer failure. For hook-only sources show last activity and unknown liveness. A new unrelated prompt creates new run; explicitly correlated continuation resumes waiting run. Stop hook is turn completion, not proof of goal completion; explicit summary/outcome required to mark COMPLETED. Missing summary must remain visible as unavailable. No fabricated tests or metrics.
## UI
GET /ui/agents: counters running/waiting/completed-unreviewed/errors, rows project/agent/branch/start/elapsed/prompt/status/last activity/result/action. Sort action required, failed, unreviewed, running, history; filter project/status/agent/date. Expand detail timeline, copy resume context, acknowledge result (does not change execution status). Poll every 5 s with backoff and stale indicator; sidebar count unacknowledged actionable runs. Optional Today link with user confirmation only. No send approval/commands to agents in MVP.
## Storage/API
Proposed memory.agent_sessions, memory.agent_runs, memory.agent_events; inspect existing agent_workspace_runs audit before deciding reuse, preserve compatibility. Add new Flyway migration only; never edit applied migrations. GET /api/agents/sessions, GET /api/agents/runs (paginated), GET /api/agents/runs/{id}, GET /api/agents/runs/{id}/events (paginated), POST /api/agents/runs/{id}/acknowledge (idempotent), GET /ui/agents. Index status/date/session and unique IDs. Configurable retention (proposed 30 days for terminal runs, purge related events; never purge active runs automatically).
## Integration
Local reporter reads stdin, normalizes provider events, redacts locally, sends HTTP. Global opt-in config, no per-repo duplication. Verify installed Qwen Code version and actual hook payloads, then map SessionStart/UserPromptSubmit/PostToolUse/Stop/SessionEnd where supported; permission/question hooks only if supported. No assumption IDEA plugin exposes hooks: discovery, supported adapter or manual reporter fallback, document limits. Hook-only clients do not claim heartbeat. Optional local spool with bounded size, permissions 0600, retry/backoff, stable IDs, FIFO per session, bounded execution time; fail open so agent continues even if Memory down. Avoid full transcript/tool output/source/diff/env capture. Default endpoint is loopback; the deployment must restrict access to the unauthenticated ingest endpoint. Qwen hooks trigger background delivery; queued events retry on later hooks. Redact secrets before disk/network; allow metadata-only mode; UI escape untrusted strings, never execute agent output. No external LLM summarization of corporate content; optional approved internal AgentClient later, opt-in, outside ingest path.
## Handoff
Prefer structured report from agent instruction: goal, completed work, checks (observed vs reported), unresolved issue, next action, resume context. Fallback sanitized final response if exposed, otherwise no summary. Keep original prompt separate. No extra model required for MVP.
## Delivery
1. Protocol/schema/reporter and fixtures; 2. Memory persistence/API/UI; 3. Qwen end-to-end integration and attention/review flow; 4. IDEA discovery/adapter if supported. Later: SSE, daily report, conflict detection, task linking, cross-agent handoff. Do not implement orchestration.
## Verification
Unit state machine and adapter fixture tests; integration PostgreSQL dedup/order/restart; E2E parallel runs, waiting/resume, terminal/unknown, missing hooks, offline replay, no secret leakage, sidebar, legacy UI and Intake regression. Local agent supplies evidence and report; user approval and merge precede Implemented status.
