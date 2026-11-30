# Agent Mission Control

Use a disposable PostgreSQL database with Memory profile `ollama`. Configure
`APP_MISSION_CONTROL_REPORTER_TOKEN` to a test-only token and set
`app.mission-control.heartbeat-ttl-seconds=2` for the stale/recovery check.

1. Export `AMC_BASE` for the running instance, `AMC_TOKEN` for the reporter
   token, a new `AMC_TEST_ID` beginning with `amc-e2e-`, and
   `AMC_SHORT_HEARTBEAT_TTL=1` when using the two-second TTL.
2. Run `python3 JavaMemoryService/test_e2e/agent-mission-control.py`. It checks
   five independent sessions in one project, replay and sequence gaps,
   lifecycle and badge behavior, auth, size limits and legacy UI routes.
3. In `JavaMemoryService/test_e2e`, run
   `PLAYWRIGHT_BASE_URL="$AMC_BASE" npx playwright test agent-mission-control.spec.js`.
   This covers five rows, filters, escaped prompt, timeline, Acknowledge and
   polling failure/recovery.
4. Restart the service with the same database, then run the HTTP script again
   with `--after-restart` and the same marker.
5. Run `python3 agent-integrations/qwen-code/smoke.py` from the checkout.
   It uses the installed Qwen executable, a temporary Qwen configuration and
   synthetic responses from a loopback model. With `AMC_BASE` and `AMC_TOKEN`
   set, it also delivers the events and verifies the run and page response.
6. On the test database, look up the exact session IDs by the printed project
   markers. In one transaction delete those sessions' rows from
   `memory.agent_events`, then `memory.agent_runs`, then `memory.agent_sessions`.

For a UI demonstration, load `/ui/agents`, filter by the fixture marker, and
open the completed run timeline. To see the waiting state live, queue an
ACTION_REQUIRED event for an active manual run and flush the reporter. The
Agents badge increments. Explicitly queue TASK_RESUME for that run to return it
to RUNNING. Open the stopped Qwen run to see the last response and unknown
outcome.
