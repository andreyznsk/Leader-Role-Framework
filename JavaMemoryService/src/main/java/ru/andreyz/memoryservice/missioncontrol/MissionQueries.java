package ru.andreyz.memoryservice.missioncontrol;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;

@Service
public class MissionQueries {
    private static final String ATTENTION = "('WAITING', 'COMPLETED', 'FAILED', 'INTERRUPTED', 'STOPPED')";
    static final String RUNS = " FROM memory.agent_runs r JOIN memory.agent_sessions s ON r.session_id = s.session_id ";
    private static final String RUN_COLUMNS = "SELECT r.*, s.project, s.agent_type, s.branch, s.last_seen_at,"
            + " s.heartbeat_supported, s.workspace_id, s.started_at AS session_started_at, s.ended_at AS session_ended_at";
    static final String AMC_VISIBLE = "r.amc_hidden_at IS NULL AND s.session_role IS DISTINCT FROM 'CHILD'";
    static final String TERMINAL = "r.status IN ('COMPLETED','FAILED','INTERRUPTED','STOPPED','CANCELLED')";
    private static final String DEFAULT_ORDER = """
            CASE WHEN acknowledged_at IS NULL AND status = 'WAITING' THEN 0
                 WHEN acknowledged_at IS NULL AND status IN ('FAILED','INTERRUPTED') THEN 1
                 WHEN acknowledged_at IS NULL AND status IN ('COMPLETED','STOPPED') THEN 2
                 WHEN status = 'RUNNING' THEN 3 ELSE 4 END, updated_at DESC
            """;
    private static final Map<String, String> SORT_COLUMNS = Map.of(
            "project", "project", "agent", "agent_type", "status", "status",
            "startedAt", "started_at", "updatedAt", "updated_at");
    static final Set<String> STATUSES = Set.of("RUNNING", "WAITING", "COMPLETED", "FAILED", "INTERRUPTED",
            "STOPPED", "CANCELLED");
    private final JdbcTemplate db;
    private final ObjectMapper json;
    private final long heartbeatSeconds;

    MissionQueries(JdbcTemplate db, ObjectMapper json,
                   @Value("${app.mission-control.heartbeat-ttl-seconds:120}") long heartbeatSeconds) {
        this.db = db;
        this.json = json;
        this.heartbeatSeconds = heartbeatSeconds;
    }

    public record Counts(long running, long waiting, long completedUnreviewed, long errors, long actionable) { }
    record Page<T>(List<T> items, int page, int size, boolean hasMore) { }
    record SessionGroup(String sessionId, List<Run> runs) { }
    record ProjectGroup(String key, String project, List<Run> runs) { }
    record Session(String sessionId, String agentType, String project, String workspaceId, String branch,
                   OffsetDateTime startedAt, OffsetDateTime lastSeenAt, OffsetDateTime endedAt,
                   boolean heartbeatSupported, String status, String connectivity) { }
    record Run(String runId, String sessionId, String project, String agentType, String branch,
               String initialPrompt, OffsetDateTime startedAt, OffsetDateTime sessionStartedAt, OffsetDateTime updatedAt, OffsetDateTime endedAt,
               String status, String summary, String lastActivity, String nextAction, String resumeContext,
               OffsetDateTime acknowledgedAt, String connectivity, OffsetDateTime lastSeenAt) { }
    record Event(String eventId, String eventType, String sessionId, String runId, long sequence,
                 OffsetDateTime occurredAt, OffsetDateTime receivedAt, JsonNode payload) { }

    public long actionable() {
        return db.queryForObject("SELECT COUNT(*)" + RUNS + "WHERE " + AMC_VISIBLE
                + " AND r.acknowledged_at IS NULL AND r.status IN " + ATTENTION, Long.class);
    }

    Counts counts(boolean amc) {
        return db.queryForObject("""
                SELECT COUNT(CASE WHEN status = 'RUNNING' THEN 1 END) AS running,
                       COUNT(CASE WHEN status = 'WAITING' THEN 1 END) AS waiting,
                       COUNT(CASE WHEN status = 'COMPLETED' AND acknowledged_at IS NULL THEN 1 END) AS completed,
                       COUNT(CASE WHEN status IN ('FAILED', 'INTERRUPTED') THEN 1 END) AS errors,
                       COUNT(CASE WHEN status IN %s AND acknowledged_at IS NULL THEN 1 END) AS actionable
                """.formatted(ATTENTION) + RUNS + (amc ? "WHERE " + AMC_VISIBLE : ""),
                (rs, n) -> new Counts(rs.getLong("running"), rs.getLong("waiting"),
                        rs.getLong("completed"), rs.getLong("errors"), rs.getLong("actionable")));
    }

    Page<Session> sessions(int page, int size) {
        return paginate(db.query("""
                SELECT s.*, EXISTS (SELECT 1 FROM memory.agent_runs r WHERE r.session_id = s.session_id
                    AND r.status IN ('RUNNING', 'WAITING')) AS active
                FROM memory.agent_sessions s WHERE purged = FALSE
                ORDER BY started_at DESC, session_id LIMIT ? OFFSET ?
                """, (rs, n) -> new Session(rs.getString("session_id"), rs.getString("agent_type"),
                rs.getString("project"), rs.getString("workspace_id"), rs.getString("branch"),
                time(rs, "started_at"), time(rs, "last_seen_at"), time(rs, "ended_at"),
                rs.getBoolean("heartbeat_supported"), rs.getObject("ended_at") != null ? "ENDED"
                        : rs.getBoolean("active") ? "ACTIVE" : "IDLE", connectivity(rs, "ended_at")),
                size + 1, (long) page * size), page, size);
    }

    Page<?> runs(String project, String agent, String status, LocalDate from, LocalDate to, int page, int size,
                 boolean amc, String sort, String direction, boolean grouped, boolean bySession) {
        if ((status != null && !status.isEmpty() && !STATUSES.contains(status))
                || (from != null && to != null && from.isAfter(to))) {
            throw new MissionException(400, "INVALID_FILTER");
        }
        if ((!sort.isEmpty() && !SORT_COLUMNS.containsKey(sort)) || !Set.of("asc", "desc").contains(direction)) {
            throw new MissionException(400, "INVALID_SORT");
        }
        String order = sort.isEmpty() || (grouped && sort.equals("project")) ? DEFAULT_ORDER
                : SORT_COLUMNS.get(sort) + " " + direction + " NULLS LAST";
        order += ", run_id";
        var sql = new StringBuilder(RUN_COLUMNS).append(RUNS).append(" WHERE ")
                .append(amc ? AMC_VISIBLE : "1 = 1");
        var args = new ArrayList<>();
        add(sql, args, " AND s.project = ?", project);
        add(sql, args, " AND s.agent_type = ?", agent);
        add(sql, args, " AND r.status = ?", status);
        if (from != null) add(sql, args, " AND r.started_at >= ?", from.atStartOfDay().atOffset(ZoneOffset.UTC));
        if (to != null) add(sql, args, " AND r.started_at < ?", to.plusDays(1).atStartOfDay().atOffset(ZoneOffset.UTC));
        if (grouped) return projectGroups(sql.toString(), args, page, size, order,
                sort.equals("project") ? direction : "asc");
        if (bySession) return sessionGroups(sql.toString(), args, page, size, order);
        sql.append(" ORDER BY ").append(order).append(" LIMIT ? OFFSET ?");
        args.add(size + 1);
        args.add((long) page * size);
        return paginate(db.query(sql.toString(), this::mapRun, args.toArray()), page, size);
    }

    private Page<SessionGroup> sessionGroups(String filtered, List<Object> args, int page, int size, String order) {
        args.add(size + 1);
        args.add((long) page * size);
        var sessions = new LinkedHashMap<String, SessionGroup>();
        db.query("""
                WITH filtered AS (%s),
                ordered AS (
                    SELECT filtered.*, ROW_NUMBER() OVER (ORDER BY %s) AS run_order FROM filtered
                ), selected AS (
                    SELECT session_id, MIN(run_order) AS session_order FROM ordered
                    GROUP BY session_id ORDER BY session_order LIMIT ? OFFSET ?
                )
                SELECT ordered.* FROM ordered JOIN selected USING (session_id)
                ORDER BY selected.session_order, ordered.run_order
                """.formatted(filtered, order), rs -> {
            String id = rs.getString("session_id");
            var session = sessions.computeIfAbsent(id, key -> new SessionGroup(key, new ArrayList<>()));
            if (sessions.size() <= size) session.runs().add(mapRun(rs, 0));
        }, args.toArray());
        return paginate(new ArrayList<>(sessions.values()), page, size);
    }

    private Page<ProjectGroup> projectGroups(String filtered, List<Object> args, int page, int size,
                                             String runOrder, String groupDirection) {
        long offset = (long) page * size;
        args.add(offset);
        args.add(offset + size + 1);
        var groups = new LinkedHashMap<String, ProjectGroup>();
        db.query("""
                WITH filtered AS (%s),
                keyed AS (
                    SELECT filtered.*, CASE
                        WHEN NULLIF(BTRIM(project), '') IS NULL THEN 'unassigned'
                        WHEN NULLIF(BTRIM(workspace_id), '') IS NOT NULL THEN 'workspace:' || workspace_id
                        ELSE 'session:' || session_id END AS group_key FROM filtered
                ), named AS (
                    SELECT keyed.*, MIN(NULLIF(BTRIM(project), '')) OVER (PARTITION BY group_key) AS group_name
                    FROM keyed
                ), ranked AS (
                    SELECT named.*, DENSE_RANK() OVER (ORDER BY group_name %s NULLS LAST, group_key) AS group_rank
                    FROM named
                )
                SELECT * FROM ranked WHERE group_rank > ? AND group_rank <= ?
                ORDER BY group_rank, %s
                """.formatted(filtered, groupDirection, runOrder), rs -> {
            String key = rs.getString("group_key");
            String name = rs.getString("group_name");
            var group = groups.computeIfAbsent(key, ignored -> new ProjectGroup(key, name, new ArrayList<>()));
            if (rs.getLong("group_rank") <= offset + size) group.runs().add(mapRun(rs, 0));
        }, args.toArray());
        return paginate(new ArrayList<>(groups.values()), page, size);
    }

    Run run(String id) {
        return db.query(RUN_COLUMNS + RUNS + "WHERE r.run_id = ?", this::mapRun, id).stream()
                .findFirst().orElseThrow(() -> new MissionException(404, "RUN_NOT_FOUND"));
    }

    Page<Event> events(String id, int page, int size) {
        run(id);
        return paginate(db.query("""
                SELECT * FROM memory.agent_events WHERE run_id = ? OR
                    (run_id IS NULL AND event_type IN ('SESSION_START', 'SESSION_END', 'SUBAGENT_ACTIVITY')
                         AND session_id = (SELECT session_id FROM memory.agent_runs WHERE run_id = ?))
                ORDER BY sequence LIMIT ? OFFSET ?
                """, (rs, n) -> new Event(rs.getString("event_id"), rs.getString("event_type"),
                rs.getString("session_id"), rs.getString("run_id"), rs.getLong("sequence"),
                time(rs, "occurred_at"), time(rs, "received_at"), payload(rs.getString("payload"))),
                id, id, size + 1, (long) page * size), page, size);
    }

    void acknowledge(String id) {
        int affected = db.update("""
                UPDATE memory.agent_runs SET acknowledged_at = COALESCE(acknowledged_at, ?)
                WHERE run_id = ?
                """, OffsetDateTime.now(ZoneOffset.UTC), id);
        if (affected == 0) throw new MissionException(404, "RUN_NOT_FOUND");
    }

    private Run mapRun(ResultSet rs, int row) throws SQLException {
        return new Run(rs.getString("run_id"), rs.getString("session_id"), rs.getString("project"),
                rs.getString("agent_type"), rs.getString("branch"), rs.getString("initial_prompt"),
                time(rs, "started_at"), time(rs, "session_started_at"), time(rs, "updated_at"), time(rs, "ended_at"), rs.getString("status"),
                rs.getString("summary"), rs.getString("last_activity"), rs.getString("next_action"),
                rs.getString("resume_context"), time(rs, "acknowledged_at"), connectivity(rs, "session_ended_at"),
                time(rs, "last_seen_at"));
    }

    private String connectivity(ResultSet rs, String endedColumn) throws SQLException {
        if (rs.getObject(endedColumn) != null) return "CLOSED";
        if (!rs.getBoolean("heartbeat_supported")) return "UNKNOWN";
        return time(rs, "last_seen_at").isBefore(OffsetDateTime.now(ZoneOffset.UTC).minusSeconds(heartbeatSeconds))
                ? "STALE" : "CONNECTED";
    }

    private static OffsetDateTime time(ResultSet rs, String name) throws SQLException {
        return rs.getObject(name, OffsetDateTime.class);
    }

    private JsonNode payload(String text) throws SQLException {
        try {
            return json.readTree(text);
        } catch (JsonProcessingException e) {
            throw new SQLException("Invalid stored agent payload");
        }
    }

    private static void add(StringBuilder sql, List<Object> args, String clause, Object value) {
        if (value != null && !"".equals(value)) {
            sql.append(clause);
            args.add(value);
        }
    }

    private static <T> Page<T> paginate(List<T> items, int page, int size) {
        return new Page<>(items.subList(0, Math.min(items.size(), size)), page, size, items.size() > size);
    }
}
