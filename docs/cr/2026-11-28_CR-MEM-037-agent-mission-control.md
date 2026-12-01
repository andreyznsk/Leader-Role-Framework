# CR-MEM-037: Agent Mission Control Dashboard
**GitHub Issue:** [#95](https://github.com/andreyznsk/Leader-Role-Framework/issues/95)
**Дата:** 2026-11-28
**Статус:** Implemented
**Сервис:** MEM
**RFC:** [AMC](../rfc/RFC-agent-mission-control.md)
**ADR:** [Lifecycle protocol](../adr/ADR-agent-lifecycle-event-protocol.md)
**Зависимость:** [CR-ARCH-008](2026-11-28_CR-ARCH-008-agent-lifecycle-protocol.md)

## Проблема / Мотивация
Техлид запускает несколько AI-агентов в IDEA и CLI, переключается на встречи и теряет контекст. Цель: за 30 секунд после встречи увидеть исходные запросы, текущие действия, результаты и вопросы агентов.
## Решение / задание код-агенту
1. Изучи AGENT.md, ARCHITECTURE.md, JavaMemoryService RFC, новый RFC/ADR и оба CR. Проверь существующие Agent Workspace, agent_workspace_runs, layout/sidebar badge polling, security, миграции. Не ломай существующий UI, MCP, Intake. Реализуй AMC отдельным feature package в JavaMemoryService, без нового сервиса/Kafka.
2. Persistence: memory.agent_sessions, agent_runs, agent_events (либо обоснованное совместимое переиспользование audit после анализа). Новая Flyway migration, не менять примененные. FK, уникальные event IDs, sequence per session, indexes, timestamps UTC, transaction event+projection. Idempotency и concurrency: одинаковый replay no-op success, конфликт eventId 409, gaps buffer/retry, terminal state не регрессирует. Retention configurable, suggested 30d terminal only; active never auto-purged.
3. Implement API: POST /api/agents/events; GET /api/agents/sessions; GET /api/agents/runs (filters project/agent/status/date, pagination); GET /api/agents/runs/{id}; GET /api/agents/runs/{id}/events; POST /api/agents/runs/{id}/acknowledge. Validate schema, auth, payload bounds, errors per RFC. Endpoint only authorized local/corporate clients; no secrets/log raw content; escape UI text, no executable payload. Telemetry does not create or change operational tasks; Today linkage optional with explicit confirmation via existing policy.
4. Lifecycle per RFC: IDLE session; RUNNING, WAITING, COMPLETED, FAILED, STOPPED, CANCELLED, INTERRUPTED runs; STALE connectivity overlay only with heartbeat support. Separate human review from execution status; session end never implies success. Show unknown state/summary honestly. Store original sanitized prompt separately; follow-up explicitly correlated or new run.
5. UI /ui/agents using existing Thymeleaf layout and style. Menu Agents + unacknowledged actionable counter (integrate existing badge poller). Counters Running / Waiting / Completed unreviewed / Errors. One row per run, project, provider, branch, start time, elapsed, initial prompt, last activity, status, summary, next action. Priority attention/failed/unreviewed/running/history. Filters and expandable timeline; copy Resume Context; acknowledge idempotent, retains history. Poll ~5 s with backoff and connection warning. UI should remain readable with 5+ agents. No remote execution or approve commands in MVP.
6. Tests: unit lifecycle, validation, dedup/order/concurrency; integration PostgreSQL migration/restart and security; E2E scenarios under JavaMemoryService/test_e2e with unique test markers and cleanup. Use mock events then real Qwen adapter from ARCH-008. Test old Today/Workspace/Intake flows. Report actual results and unresolved limitations.
## API / БД
Normative detail in RFC. No change to AgentClient interface. Existing operational write via Intake stays unchanged. New migration only, review schema names and existing audit table before implementation.
## Acceptance Criteria
- [ ] Five parallel synthetic runs (including two same-project sessions) appear independently in UI within polling interval.
- [ ] Initial prompt/project/agent/start/status and result/next action visible; details show event history.
- [ ] WAITING raises sidebar counter; explicit resume returns RUNNING; completion/failed/unknown distinguished; acknowledge removes attention without losing history or changing execution status.
- [ ] Duplicate and reordered events cannot duplicate runs or regress terminal states; persistence survives Memory restart.
- [ ] Hook-only client never falsely marked dead; heartbeat-enabled stale and recovery tested; abrupt session end is not success.
- [ ] Unauthorized/invalid/oversize requests rejected; HTML injection escaped, no raw secrets logged; no operational writes bypass Intake.
- [ ] Qwen actual hook smoke verifies start -> UI -> result or honest unknown; document IDEA limitations.
- [ ] Existing Agent Workspace, Today, MCP and Intake regression checks pass; E2E report committed.
## Принятое изменение требований
По запросу пользователя endpoint приёма событий работает без токена; доступ к порту ограничивается окружением развёртывания. Пользователь подтвердил работу дашборда и локального Qwen и выполнение проверок вручную. Результаты автоматизированных проверок и ограничения на момент их проведения указаны в [отчёте](../../test-runner/reports/TEST-REPORT-2026-11-30-CR-MEM-037.md).
## Workflow
Use feature/MEM-037-2026-11-28. Implement protocol/fixtures first with ARCH-008, then backend, UI, real adapter smoke. Read local instructions, use e2e-test-runner, keep separate commits. After user verification reconcile all relevant RFC/ARCHITECTURE/README, update registry and statuses per workflow; open PR referencing both issues, close on successful merge, never mark Implemented prematurely.
## Out of scope
SSE, orchestration, Kafka, remote approval/commands, automatic Today tasks, daily report, conflict detection, external model summarization. Resume Context is copyable handoff, not automatic agent migration.
