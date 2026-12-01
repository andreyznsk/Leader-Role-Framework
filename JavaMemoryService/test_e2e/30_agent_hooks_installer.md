# Global AMC installer

- **Service** JavaMemoryService
- **Profiles** local (8082) and ollama (8090)
- **Priority** HIGH

## Preconditions

Use a disposable PostgreSQL database. Start Memory bound to loopback and
set `AMC_BASE` to its base URL. Run commands from the repository root.
When overriding the profile datasource URL, include `currentSchema=memory`
so that unqualified application queries use the schema managed by Flyway.

## Steps

1. Run `python3 -B -m unittest discover -s agent-integrations -v`.
   Expect all installer and reporter tests to pass, including delivery
   from the fixture payloads for all four providers.
2. Run `agent-integrations/install.sh doctor --test-event --endpoint
   "$AMC_BASE/api/agents/events"` and record the printed synthetic session ID.
   GET `$AMC_BASE/api/agents/runs?agent=amc-doctor` and verify that this ID has
   status `COMPLETED`. GET `$AMC_BASE/ui/agents` and expect HTTP 200.
   Repeat for both profiles.
3. Run `python3 -B agent-integrations/smoke.py --memory "$AMC_BASE"` with Qwen
   Code 0.29.1 and Claude Code 2.1.220 available. If the system Qwen launcher
   selects a different release under a disposable HOME, pass `--qwen`
   with the path to the 0.29.1 executable. Expect both real CLIs to emit
   `TASK_STOPPED` and Memory to show `STOPPED` with no captured summary.
4. Run the [AMC regression scenario](29_agent_mission_control.md) against the
   same disposable database.

## Cleanup

Stop the disposable Memory process and discard its test database.
The native smoke runner removes its temporary HOME.
