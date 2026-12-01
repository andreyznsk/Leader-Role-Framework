# CR-ARCH-009: Universal Agent Hooks Installer
**GitHub Issue:** [#97](https://github.com/andreyznsk/Leader-Role-Framework/issues/97)
**Дата:** 2026-11-30
**Статус:** Approved
**Сервис:** ARCH / Agent integrations
**Зависимости:** CR-ARCH-008 (#94), CR-MEM-037 (#95), PR #96 merged into master at 7a35ea7b135d4ceabb5cda45dccec3eb89a9d73c.
**RFC:** [Installer](../rfc/RFC-agent-hooks-installer.md)

## Проблема
AMC реализован. В master уже есть agent-integrations/agent-reporter.py, JSON schema v1, SQLite spool, qwen-code/install.py (preview/install/uninstall), config.example.json, README и manual fallback. Нужна единая глобальная установка для нескольких CLI, без дублирования транспорта и ручной настройки каждого проекта.

## Задание локальному код-агенту
1. Прочитай AGENT.md, ARCHITECTURE.md, RFC AMC, этот CR и RFC Installer, текущий reporter, Qwen installer, fixtures/tests. Составь implementation plan. Не переписывай рабочий AMC backend, схему событий и spool без необходимости.
2. Реализуй единый Python CLI и shell entrypoint agent-integrations/install.sh: detect, preview (dry-run), install --agent NAME / --all, status, doctor, update, uninstall --agent NAME / --all. Без sudo, macOS/Linux/SberOS. Явное согласие на установку, неинтерактивный режим для автоматизации, безопасные exit codes. detect/status/preview не меняют файлы.
3. Вынеси переиспользуемое управление конфигурациями, backups, locks, ownership manifest, атомарные записи и rollback. Сохрани legacy Qwen CLI и существующие пользовательские hooks; обнаруживай и мигрируй старые AMC entries только при однозначном совпадении, не дублируй. Uninstall удаляет только принадлежащие AMC записи, не восстанавливает целиком устаревший backup поверх чужих изменений. При конфликте/поврежденном конфиге остановись и выведи безопасную диагностику.
4. Установи reporter, schema и адаптеры в стабильный пользовательский каталог (предложение ~/.local/share/leaderos-amc), не привязывай hooks к checkout. Общий конфиг endpoint и capture mode; текущий default reporter 8082, профиль ollama документирован на 8090. Явный endpoint, переменная AMC_ENDPOINT override, запрет URL credentials/query/fragment, внешние адреса только opt-in в доверенной сети. Нынешний ingest без токена: не имитировать auth; loopback default; документировать границу доверия. Metadata-only по умолчанию, --capture-content явный opt-in; не выводить raw config, секреты или prompts.
5. Qwen Code — обязательная поддержка, регрессия с 0.29.1 и проверка установленной версии. Claude Code — следующий приоритет, Codex CLI и OpenCode — discovery реальных версий и официальных hook/plugin контрактов, затем адаптеры там, где подтверждено. Для OpenCode допустим plugin вместо hooks; для неподдерживаемой версии статус UNSUPPORTED и manual fallback, никаких фиктивных hook names. IDEA/GigaCode — discovery/manual fallback, не обещать автоматическую интеграцию. Сохрани раздельные source IDs по провайдерам; нормализуй события через общий reporter, не дублируй SQLite/HTTP. Stop не означает COMPLETED; неизвестный результат честно показывать.
6. doctor: версия, конфиг, наличие reporter/schema, корректный endpoint, проверка доступности Memory без рабочих данных; отдельный явный --test-event отправляет синтетическую сессию с уникальным ID и корректным завершением, не удаляет чужую историю. Offline install допустим, статус доставки отличать от установки. Не менять permissions/approval policy агента.
7. Тесты в изолированных HOME/config roots: fixtures каждого поддержанного провайдера, повторная установка, update, uninstall, чужие hooks до/после, поврежденный JSON/TOML, пробелы в путях, коллизии, недоступный Memory, metadata-only, legacy migration, concurrent writes. Проверить реальные агенты, доступные локально, документировать непроверенные. E2E Qwen + еще один подтвержденный провайдер при наличии; если отсутствует — fixture + явный blocker. Отчет PASS/FAIL, инструкции установки/отката, README/RFC/ARCHITECTURE updates после проверки. Не менять примененные Flyway migrations.

## API / БД
Без изменения Memory API/БД в MVP. Существующий POST /api/agents/events, protocol v1, SQLite queue. Отдельный backend auth CR при необходимости.

## Acceptance Criteria
- [ ] Единый CLI detect/preview/install/status/doctor/update/uninstall, dry-run не пишет файлы.
- [ ] Qwen global install и legacy migration сохраняют чужие hooks; повторный install не дублирует записи.
- [ ] Claude/Codex/OpenCode имеют проверенную матрицу версий и capability; unsupported не изменяет конфиг; IDEA manual fallback сохранен.
- [ ] Reporter/schema установлены в стабильное место; один endpoint для всех, 8082/8090 проверены; metadata-only default.
- [ ] Atomic write, private backup, lock, ownership manifest и точечный uninstall; rollback и конфликтные сценарии покрыты.
- [ ] Секреты и полный конфиг не печатаются; отсутствие Memory не мешает агенту; нет изменений security/approval settings.
- [ ] doctor различает configured/reachable/unsupported; test-event opt-in, синтетические события корректно отображаются в AMC.
- [ ] Изолированные unit/fixture tests и доступные live smoke/E2E с отчетом; Qwen и AMC regression не сломаны.
- [ ] README содержит команды установки/обновления/удаления, ограничения версий и troubleshooting.

## Workflow
Ветка feature/ARCH-009-2026-11-30. Код-агент берет связанный Issue, делает раздельные коммиты, E2E по AGENT.md, PR без автоматического merge; Implemented только после приемки/merge. Не включать реальные конфиги и секреты в git.
