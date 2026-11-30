# CR-ARCH-008: Agent Lifecycle Protocol & Hooks Integration
**GitHub Issue:** [#94](https://github.com/andreyznsk/Leader-Role-Framework/issues/94)
**Дата:** 2026-11-28
**Статус:** Approved
**Сервис:** ARCH / MEM
**RFC:** [AMC](../rfc/RFC-agent-mission-control.md)
**ADR:** [Lifecycle protocol](../adr/ADR-agent-lifecycle-event-protocol.md)
**Связанный CR:** [CR-MEM-037](2026-11-28_CR-MEM-037-agent-mission-control.md)

## Проблема / Мотивация
Параллельные агенты Qwen Code CLI и IDEA работают в разных окнах; после встречи сложно понять исходную цель, прогресс, результат и требуемое вмешательство. Нужна автоматическая, агент-агностичная телеметрия без влияния на работу.
## Решение / задание код-агенту
1. Прочитай AGENT.md, ARCHITECTURE.md, действующие RFC, этот CR, связанный CR и новый RFC/ADR. Проверь фактическую структуру и версии. Не заменяй существующий AgentClient.
2. Создай agent-integrations/README.md, schemas/agent-event.json, agent-reporter.py (или обоснованный эквивалент), qwen-code/ с примером конфигурации и fixture tests. Версионированная JSON schema v1; обязательные идентификаторы, sequence, timestamps, payload по типу. Общий HTTP transport, stdin для адаптеров. Стабильные IDs при retry; разделение нескольких сессий одного проекта; автоматический project/branch без передачи секретов или полного пути по умолчанию.
3. Проверь установленный Qwen Code и реальные payload hooks: SessionStart, UserPromptSubmit, PostToolUse, Stop, SessionEnd; отдельно выясни permission/question hooks. Не выдумывай события или поля. Глобальная opt-in установка, не перезаписывать пользовательские hooks; документировать install/uninstall и merge существующей конфигурации. Если API отсутствует, явный manual reporter/structured handoff fallback. Stop = завершение ответа, не обязательно успех задачи. ACTION_REQUIRED только при подтвержденном сигнале. TASK_RESUME только при явной корреляции.
4. Fail-open: короткий timeout, bounded local spool с правами 0600, retry/backoff, порядок событий, стабильные IDs. Не блокировать работу агента при недоступном Memory. Не записывать raw prompts в spool до redaction; opt-in content capture и metadata-only режим. Не передавать токены, env, исходники, полные transcript/diff, корпоративные данные вне разрешенной границы. Endpoint/token настраиваются локально; не коммитить реальные секреты.
5. Handoff: структурированное резюме goal/completed/checks/unresolved/nextAction/resumeContext; брать доступный санитизированный финальный ответ как fallback. Не запускать дополнительную модель в hook; если данных нет, показать неизвестный итог. Heartbeat только при реальной поддержке. Для IDEA сначала discovery конкретного плагина/version, затем supported adapter или ручной fallback; не объявлять полноценную интеграцию без проверки.
6. Согласуй контракт с CR-MEM-037; тестируй на mock HTTP receiver до backend, затем сквозной smoke. Документируй ограничения каждого провайдера и пример подключения произвольного CLI.
## API / БД
POST /api/agents/events по RFC; БД принадлежит CR-MEM-037. Адаптеры не обращаются напрямую к PostgreSQL или RAG.
## Acceptance Criteria
- [ ] JSON schema v1 и fixture tests для start/progress/wait/resume/complete/failed/stopped/session end.
- [ ] Два параллельных CLI окна одного проекта имеют разные session/run ID.
- [ ] Установленная версия Qwen и реальные hooks проверены, mapping и ограничения документированы; глобальная настройка не ломает существующие hooks.
- [ ] Stop без доказанного результата не превращается в COMPLETED; structured handoff доступен либо явно отсутствует.
- [ ] Недоступность Memory не прерывает работу; повторная доставка сохраняет IDs и порядок, очередь ограничена.
- [ ] Секреты не попадают в HTTP/spool/logs; metadata-only работает.
- [ ] IDEA capability discovery выполнен, поддерживаемый способ или ручной fallback описан.
- [ ] Qwen -> Memory -> UI smoke после реализации CR-MEM-037; тестовый отчёт с фактическими PASS/FAIL.
## Принятое изменение требований
По запросу пользователя endpoint приёма событий работает без токена; доступ к порту ограничивается окружением развёртывания. Пользователь подтвердил работу дашборда и локального Qwen. Оставшиеся ограничения и непройденные проверки указаны в [отчёте](../../test-runner/reports/TEST-REPORT-2026-11-30-CR-MEM-037.md).
## Workflow
Работать в feature/MEM-037-2026-11-28, начать с protocol/schema/fixtures, затем согласовать backend и выполнить реальный smoke. Не менять applied migrations. Создать E2E сценарии и прогнать skill e2e-test-runner по AGENT.md. Коммиты логически раздельные, PR с ссылками на оба Issue; статус Implemented/закрытие после пользовательской проверки и merge; актуализировать RFC/ARCHITECTURE/README и реестр по workflow.
