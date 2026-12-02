package ru.andreyz.memoryservice.missioncontrol;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.Map;
import java.util.Set;

@Service
class MissionIngest {
    private static final Set<String> ACTIVE = Set.of("RUNNING", "WAITING");
    private final JdbcTemplate db;
    private final long retentionDays;

    MissionIngest(JdbcTemplate db, @Value("${app.mission-control.retention-days:30}") long retentionDays) {
        this.db = db;
        this.retentionDays = retentionDays;
    }

    @Transactional
    public void ingest(AgentEvent event) {
        if (replayed(event)) return;
        var now = OffsetDateTime.now(ZoneOffset.UTC);
        if (event.type() == AgentEvent.Type.SESSION_START && event.sequence() == 1) {
            db.update("""
                    INSERT INTO memory.agent_sessions
                        (session_id, agent_type, project, workspace_id, branch, started_at,
                         last_seen_at, heartbeat_supported, session_role, last_sequence)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0) ON CONFLICT DO NOTHING
                    """, event.sessionId(), event.text("agentType"), event.text("project"),
                    event.text("workspaceId"), event.text("branch"), event.timestamp(), now,
                    event.payload().get("heartbeatSupported").booleanValue(), event.text("sessionRole"));
        }
        var rows = db.queryForList("""
                SELECT last_sequence, ended_at, purged FROM memory.agent_sessions
                WHERE session_id = ? FOR UPDATE
                """, event.sessionId());
        if (replayed(event)) return;
        if (rows.isEmpty()) throw gap(1);
        var session = rows.getFirst();
        long last = ((Number) session.get("last_sequence")).longValue();
        if (event.sequence() <= last) throw conflict("SEQUENCE_CONFLICT");
        if (event.sequence() != last + 1) throw gap(last + 1);
        if (Boolean.TRUE.equals(session.get("purged"))) throw conflict("SESSION_CLOSED");
        if (event.type() == AgentEvent.Type.SESSION_START && last != 0) throw conflict("SESSION_EXISTS");
        if (session.get("ended_at") != null) {
            // A late observation about a known terminal run is still useful in the timeline.
            if (event.runId() == null || event.type() == AgentEvent.Type.TASK_START
                    || event.type() == AgentEvent.Type.HEARTBEAT) throw conflict("SESSION_CLOSED");
        }

        project(event);
        db.update("""
                INSERT INTO memory.agent_events
                    (event_id, session_id, run_id, sequence, event_type, occurred_at, received_at, payload, fingerprint)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, event.eventId(), event.sessionId(), event.runId(), event.sequence(), event.type().name(),
                event.timestamp(), now, event.payload().toString(), event.fingerprint());
        db.update("""
                UPDATE memory.agent_sessions SET last_sequence = ?, last_seen_at = GREATEST(last_seen_at, ?)
                WHERE session_id = ?
                """, event.sequence(), now, event.sessionId());
    }

    private boolean replayed(AgentEvent event) {
        var matches = db.queryForList("SELECT fingerprint FROM memory.agent_events WHERE event_id = ?",
                String.class, event.eventId());
        if (matches.isEmpty()) return false;
        if (!matches.getFirst().equals(event.fingerprint())) throw conflict("EVENT_ID_CONFLICT");
        return true;
    }

    private void project(AgentEvent event) {
        switch (event.type()) {
            case SESSION_START -> { }
            case SESSION_END -> {
                db.update("UPDATE memory.agent_sessions SET ended_at = ? WHERE session_id = ?",
                        event.timestamp(), event.sessionId());
                db.update("""
                        UPDATE memory.agent_runs
                        SET status = 'INTERRUPTED', updated_at = ?, ended_at = ?, acknowledged_at = NULL
                        WHERE session_id = ? AND status IN ('RUNNING', 'WAITING')
                        """, event.timestamp(), event.timestamp(), event.sessionId());
            }
            case TASK_START -> {
                int inserted = db.update("""
                        INSERT INTO memory.agent_runs
                            (run_id, session_id, initial_prompt, started_at, updated_at, status)
                        VALUES (?, ?, ?, ?, ?, 'RUNNING') ON CONFLICT DO NOTHING
                        """, event.runId(), event.sessionId(), event.text("prompt"), event.timestamp(),
                        event.timestamp());
                if (inserted == 0) throw conflict("RUN_EXISTS");
            }
            case HEARTBEAT, SUBAGENT_ACTIVITY -> {
                if (event.runId() != null) runStatus(event);
            }
            default -> projectRun(event);
        }
    }

    private String runStatus(AgentEvent event) {
        var rows = db.queryForList("SELECT status FROM memory.agent_runs WHERE session_id = ? AND run_id = ?",
                String.class, event.sessionId(), event.runId());
        if (rows.isEmpty()) throw conflict("UNKNOWN_RUN");
        return rows.getFirst();
    }

    private void projectRun(AgentEvent event) {
        String previous = runStatus(event);
        if (!ACTIVE.contains(previous)) return;
        String status = switch (event.type()) {
            case ACTION_REQUIRED -> "WAITING";
            case TASK_RESUME -> {
                if (!previous.equals("WAITING")) throw conflict("INVALID_TRANSITION");
                yield "RUNNING";
            }
            case TASK_COMPLETE -> "COMPLETED";
            case TASK_FAILED -> "FAILED";
            case TASK_STOPPED -> "STOPPED";
            case TASK_CANCELLED -> "CANCELLED";
            default -> previous;
        };
        String action = switch (event.type()) {
            case ACTION_REQUIRED -> event.payload().path("nextAction").asText(event.text("question"));
            case TASK_COMPLETE -> event.text("nextAction");
            default -> null;
        };
        boolean attentionChanged = event.type() != AgentEvent.Type.TASK_PROGRESS;
        db.update("""
                UPDATE memory.agent_runs
                SET status = ?, updated_at = ?, ended_at = ?,
                    last_activity = COALESCE(?, last_activity), summary = ?,
                    next_action = CASE WHEN ? THEN ? ELSE next_action END, resume_context = ?,
                    acknowledged_at = CASE WHEN ? THEN NULL ELSE acknowledged_at END
                WHERE run_id = ?
                """, status, event.timestamp(), ACTIVE.contains(status) ? null : event.timestamp(),
                event.text("lastActivity"), event.text("summary"), attentionChanged, action,
                event.text("resumeContext"), attentionChanged, event.runId());
    }

    @Scheduled(fixedDelayString = "${app.mission-control.retention-interval-ms:86400000}",
            initialDelayString = "${app.mission-control.retention-interval-ms:86400000}")
    @Transactional
    public void retain() {
        if (retentionDays <= 0) return;
        var cutoff = OffsetDateTime.now(ZoneOffset.UTC).minusDays(retentionDays);
        var sessions = db.queryForList("""
                SELECT s.session_id FROM memory.agent_sessions s
                WHERE s.purged = FALSE AND s.ended_at < ? AND s.last_seen_at < ?
                AND NOT EXISTS (SELECT 1 FROM memory.agent_runs r WHERE r.session_id = s.session_id
                    AND (r.ended_at IS NULL OR r.ended_at >= ?))
                ORDER BY s.session_id FOR UPDATE
                """, String.class, cutoff, cutoff, cutoff);
        for (String session : sessions) {
            db.update("""
                    UPDATE memory.agent_events
                    SET run_id = NULL, event_type = NULL, occurred_at = NULL, received_at = NULL, payload = NULL
                    WHERE session_id = ?
                    """, session);
            db.update("DELETE FROM memory.agent_runs WHERE session_id = ?", session);
            db.update("""
                    UPDATE memory.agent_sessions
                    SET purged = TRUE, agent_type = NULL, project = NULL, workspace_id = NULL, branch = NULL,
                        started_at = NULL, last_seen_at = NULL, ended_at = NULL, heartbeat_supported = FALSE, session_role = NULL
                    WHERE session_id = ?
                    """, session);
        }
    }

    private static MissionException gap(long expected) {
        return new MissionException(409, Map.of("code", "SEQUENCE_GAP", "expectedSequence", expected));
    }

    private static MissionException conflict(String code) {
        return new MissionException(409, code);
    }
}
