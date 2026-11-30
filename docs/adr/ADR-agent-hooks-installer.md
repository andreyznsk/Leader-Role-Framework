# ADR: Local agent integration installer
**Дата:** 2026-11-30
**Статус:** Proposed
**RFC:** [Installer](../rfc/RFC-agent-hooks-installer.md)

## Decision
Use one local Python installer with a shell entrypoint, provider-specific capability adapters, shared configuration mutation layer and existing reporter/schema/SQLite spool. Install runtime in a stable user directory; global agent configurations reference that runtime, not repository checkout. Ownership-aware atomic mutation, private backups, explicit opt-in, read-only preview and precise uninstall. Keep Qwen legacy command compatible. Unsupported providers remain manual, not guessed hooks. No backend or protocol change.

## Alternatives
Separate installers per agent duplicate lifecycle/config logic. Direct edits from Memory UI require remote filesystem access and expand trust. Symlinks to checkout break when moved. The selected approach minimizes operational coupling.

## Consequences
Provider compatibility matrix and isolated tests required. Runtime upgrades must preserve queue/schema compatibility. Remote unauthenticated ingest remains a deployment risk; default loopback and explicit trusted-network configuration. No automatic changes to agent permissions or security policies. Accepted after implementation review.
