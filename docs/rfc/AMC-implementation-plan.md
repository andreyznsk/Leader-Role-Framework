# AMC — анализ и implementation plan

Дата: 2026-11-30. Ветка: `feature/MEM-037-2026-11-28`.
Связанные задачи: [#94](https://github.com/andreyznsk/Leader-Role-Framework/issues/94),
[#95](https://github.com/andreyznsk/Leader-Role-Framework/issues/95).
Основание: RFC-agent-mission-control, ADR-agent-lifecycle-event-protocol,
CR-ARCH-008 и CR-MEM-037. Это план реализации, не отчёт о завершении CR.

## 1. Результаты анализа

- Рабочая ветка соответствует заданию; исходный working tree чистый.
- JavaMemoryService — Spring Boot 3.5.14, Java 21, Spring Data JDBC,
  PostgreSQL schema `memory`, Flyway, Thymeleaf, Spring AI MCP, WebSocket.
- `agentworkspace/AgentChatController` вызывает существующий `AgentClient`
  и пишет аудит напрямую через JdbcTemplate. `agent_workspace_runs`
  содержит mode/provider/prompt/status/duration/error/created_at; session,
  run correlation и immutable lifecycle events отсутствуют. Переиспользовать
  эту таблицу для AMC нельзя без изменения смысла существующего аудита.
  AMC получает отдельный package `missioncontrol` и три таблицы.
- Фактическая миграция Workspace — V16; в Memory RFC остались ссылки на V11
  и описание классов, которых нет в фактической реализации. Последняя найденная
  миграция — Java V23. Для AMC зарезервировать V24, повторно проверив номер
  непосредственно перед созданием. Старые SQL/Java migrations не редактировать.
- Общий UI: `templates/fragments/layout.html`, `static/style.css`.
  `/api/ui/badges` сейчас возвращает `newIntake`, `pendingTasks`;
  поллер в layout работает раз в 10 секунд с backoff.
  `UiNavigationModelAdvice` ограничен списком контроллеров: AMC нужно добавить
  явно либо снабдить необходимыми navigation attributes в своём контроллере.
- Spring Security в module dependencies отсутствует; защиты AMC из наличия
  существующего UI предполагать нельзя. Требуется отдельная ограниченная
  область защиты AMC, без изменения auth поведения старых endpoints.
- MCP operational writes уже проходят через Intake. AMC не вызывает
  TaskService/Intake apply/RAG и не создаёт operational entities.
- Тесты: JUnit/Spring Boot, профиль test с H2 PostgreSQL compatibility;
  44 файла в src/test. Реальный PostgreSQL обязателен для race/locking/Flyway
  проверок: H2 не является доказательством корректности PostgreSQL.
- Есть Markdown E2E scenarios и Playwright (`test_e2e/tests`, Chromium,
  configurable PLAYWRIGHT_BASE_URL). `test-runner/build.sh` пропускает тесты:
  unit/integration надо запускать отдельно. Test runner требует профиль local.
- Указанный AGENT.md skill `e2e-test-runner` не найден в доступном каталоге
  skills, локальных .agents/.codex и проверенных user skill locations.
  Его вызов нельзя считать выполненным; доступен документированный runner
  `test-runner/AGENT.md`. Отсутствие skill отразить отдельно в отчёте.

## 2. Provider discovery — факты и границы проверки

Qwen Code найден вне PATH:
`~/.nvm/versions/node/v20.20.2/lib/node_modules/@qwen-code/qwen-code`.
Запуск cli-entry.js через соответствующий node с `--version` вернул **0.25.1**;
package.json подтверждает версию.

В установленных chunks обнаружены:

- `chunk-6GTPLW7K.js`: enum HookEventName с SessionStart, UserPromptSubmit,
  PostToolUse, Stop, SessionEnd, PermissionRequest, Notification и другими.
- `chunk-R4TJNV4U.js`: settings schema, arrays hook definitions,
  mergeStrategy=concat; PermissionRequest описан как показ permission dialog.
- `startInteractiveUI-PNJZF35R.js`: реальный вызов SessionEnd при cleanup.
- Общие поля hook input в `server-DUST7AZ7.js`:
  session_id, transcript_path, cwd, hook_event_name, timestamp, messages.

Это подтверждает наличие API в пакете, но **не заменяет runtime fixtures**.
До подключения адаптера надо исследовать конкретные fire* methods,
command/timeout/async settings и снять санитизированные payloads в isolated
test configuration без доступа к рабочим prompts/transcripts.
PermissionRequest не доказывает наличие универсального question hook.
Не читать transcript_path и messages в reporter по умолчанию.

IDEA: `/opt/idea/product-info.json` — IntelliJ IDEA 2025.3.4,
build 253.32098.37. По META-INF/plugin.xml установлены JetBrains AI Assistant
`com.intellij.ml.llm` 253.32098.66 и GigaCode
`com.sberworks.sberai.jarvis` 25.11.671. Какой из них подразумевается под
«IDEA Agent», пока не установлено. Нативные outbound hooks не подтверждены;
проверять каждый плагин отдельно. До подтверждения — manual reporter и
structured handoff, без заявления о полноценной IDEA integration.

## 3. Контракт и технические решения

1. Канонические wire names: schemaVersion, eventId, eventType, sessionId,
   runId, sequence, timestamp, payload — как в JSON примере RFC.
   БД отдельно хранит occurred_at/received_at. Offset timestamp обязателен;
   хранение UTC, отображение локальное. Sequence начинается с 1 на SESSION_START.
2. JSON Schema v1: discriminated payload для каждого eventType,
   runId обязателен у task events. Ограничить IDs, строки, количество полей,
   размер HTTP body (предлагается 64 KiB); unknown type/version — 400.
   Один набор fixtures используется Python и backend tests.
3. Session ID не выводится из project/branch. При native ID использовать
   provider namespace + native session identity; для manual CLI выдавать UUID.
   Run ID создаётся на каждый новый prompt; resume только при явном run ID.
   workspaceId — opaque hash, без исходного абсолютного пути.
4. В БД FK session/run, unique(event_id), unique(session_id, sequence),
   индексы для session/status/project/provider/date. Проверять принадлежность
   run к session и неизменность session metadata.
5. Транзакция ingest: создать/заблокировать session row, проверить replay,
   сравнить canonical content события, проверить next sequence и переход,
   записать event + обновить projection + last sequence, commit.
   SessionStart race защищать также DB constraints. In-memory locks недостаточны.
6. Identical replay — 200 без побочных эффектов; конфликт eventId или sequence
   — 409 с безопасным кодом ошибки. Gap — 409 SEQUENCE_GAP с expectedSequence,
   без записи события и продвижения sequence. Reporter повторяет FIFO.
   Ответ об успехе только после commit. receivedAt не участвует в сравнении replay.
7. Terminal state не регрессирует. Позднее валидное событие допускается как
   immutable observation с неизменным terminal projection; запрещённые
   корреляции возвращают явную ошибку. TASK_RESUME только WAITING -> RUNNING.
   SessionEnd переводит незавершённые runs в INTERRUPTED, не в COMPLETED.
8. STOPPED — неизвестный исход, COMPLETED требует explicit outcome/summary.
   Acknowledge хранится отдельно от execution status и идемпотентен.
   STALE вычисляется как overlay только heartbeatSupported=true; восстановление
   контакта снимает overlay. Hook-only session не объявлять мёртвой.
9. Защита: configured bearer token для external reporter; fail closed при
   отсутствии token. Browser API — local same-origin session либо scoped
   серверная browser authorization, без bearer в JS/localStorage. Для MVP
   допускается явно ограниченный loopback browser доступ с проверкой remote
   address/Origin/Host и запретом доверять X-Forwarded-For без configured proxy.
   Не расширять это исключение на remote clients. Auth/size filter выполняется
   до десериализации, streaming limit учитывает chunked body. Без permissive CORS.
10. Retention configurable: 30 дней для terminal runs; active/WAITING не удалять.
    При очистке учитывать session-level events и dedup watermark: не удалять
    shared session с активным run и не позволять старому replay воскресить
    удалённые данные. Для MVP безопаснее очищать только целиком закрытые
    sessions, все runs которых terminal и старше retention.

## 4. Этапы и отдельные коммиты

| Этап | CR | Содержимое коммита | Проверка завершения |
|---|---|---|---|
| 0 | оба | Этот анализ и план | Сверка RFC/ADR с фактическим кодом |
| 1 | ARCH-008 | Schema v1, positive/negative fixtures, protocol README | Все event types, required payloads, parallel identities, invalid inputs |
| 2 | MEM-037 | Новая V24, repository, transactional ingest, state machine | Lifecycle, replay/conflict/gap, concurrent first/start/end, rollback |
| 3 | MEM-037 | REST, scoped auth, size limits, filters/pagination, retention | PostgreSQL migration, restart, HTTP errors, unauthorized/oversize |
| 4 | MEM-037 | /ui/agents, sidebar counter, polling, timeline, copy/ack | Пять runs, две same-project sessions, XSS, backoff, old badges |
| 5 | ARCH-008 | Universal Python reporter, bounded spool, mock receiver tests | Offline/retry/order/permissions/redaction/metadata-only/latency |
| 6 | ARCH-008 | Qwen adapter, captured fixtures, opt-in merge installer/uninstaller | Реальные native hooks -> reporter -> Memory -> UI |
| 7 | ARCH-008 | IDEA discovery report и supported/manual integration guide | Только подтверждённые возможности и версии |
| 8 | оба | E2E/regression scenarios, фактический test report и demo guide | test-runner local + Playwright + PostgreSQL integration |

Fixtures precede persistence; reporter initially tests against mock receiver,
Qwen integration follows stable backend/UI. Каждый commit включает тесты своего
поведения; отдельный финальный commit собирает сквозное доказательство.

## 5. Reporter и hooks

- Hook только нормализует allowlisted поля и атомарно пишет уже redacted event
  в spool; доставка отдельным короткоживущим worker/flush command.
  Никаких LLM/network retry loops в foreground hook. Измерить hook latency.
- Metadata-only по умолчанию. Content capture — opt-in; redaction до disk/HTTP,
  без env/tool output/source/diff/transcript. Metadata также санитизируется.
- Spool directory 0700, files 0600, atomic replace, межпроцессный lock,
  bounded count/bytes/age, short connect/read timeout, exponential backoff.
  Stable serialized event и ID сохраняются при retry и crash recovery.
- Overflow не должен молча создавать sequence gaps: выделение sequence и
  durable enqueue под одним lock; если запись отклонена — sequence не тратить.
  Не удалять середину session FIFO; явно сообщать локальную потерю телеметрии
  без чувствительного текста. Fail-open return code, stdout не меняет hooks.
- Не сбрасывать sequence существующей native session при resume/restart.
  Stop -> TASK_STOPPED; PermissionRequest -> ACTION_REQUIRED только при
  проверенном факте запроса вмешательства. Новый prompt не считается resume
  без explicit correlation. Heartbeat capability не заявлять автоматически.
- Global installer opt-in, preview, backup, append own entries, preserve
  пользовательские hooks; uninstall удаляет только записи AMC.
  Реальные credentials/config не коммитить.
- Handoff сохраняет goal/completed/checks/unresolved/nextAction/resumeContext;
  reported checks отделить от фактически выполненных тестов. Нет данных —
  UI показывает «резюме отсутствует», никаких вымышленных результатов.

## 6. Test matrix и демонстрация

- Unit: полная таблица переходов, unknown outcome, WAITING/resume, terminal
  replay, SessionEnd, heartbeat/no-heartbeat, independent acknowledgement.
- Protocol/security: shared fixtures, malformed/unknown/oversize JSON,
  auth/Origin/Host, content redaction и HTML injection.
- PostgreSQL integration: чистая миграция и upgrade, FK/unique, competing
  ingest разных/одной session, eventId conflict, sequence gaps, atomic rollback,
  restart persistence, retention без потери active sessions/dedup integrity.
- Reporter: mock HTTP receiver, 401/409/5xx/timeout, FIFO retry, concurrent
  hooks, process crash, spool exhaustion, file modes, no-secret assertions.
- E2E: пять synthetic runs, same-project split, waiting/sidebar/resume,
  complete/failed/stopped/interrupted, acknowledge, timeline/copy, filters,
  pagination, disconnect/backoff/recovery, restart. Unique markers + cleanup.
- Regression: Today, Workspace Chat/Console, MCP proposal + Intake review/apply,
  существующие sidebar badge и navigation tests.
- Сборка/start/health через test-runner; unit отдельно Maven; browser tests
  через существующий Playwright. Для недоступных зависимостей писать SKIP/
  BLOCKED с причиной, не PASS. Skill availability фиксировать отдельно.
- Demo: открыть /ui/agents, запустить пять synthetic sessions, показать
  WAITING -> explicit resume -> terminal и acknowledge; затем Qwen runtime
  smoke. При отсутствии реального provider smoke синтетический не выдавать
  за подтверждение Qwen integration.

CR и REGISTRY остаются Approved; ADR/RFC не переводить в Accepted/Implemented.
Merge в master не выполнять. Финальное согласование архитектурных документов
и статусов — по workflow после пользовательской проверки.
