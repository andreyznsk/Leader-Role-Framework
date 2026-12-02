package ru.andreyz.memoryservice.missioncontrol;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.UUID;

@Service
class MissionClear {
    private final JdbcTemplate db;

    MissionClear(JdbcTemplate db) {
        this.db = db;
    }

    record Preview(UUID snapshotId, int count) { }
    record Confirmation(int hiddenCount) { }

    @Transactional
    public Preview preview() {
        UUID id = UUID.randomUUID();
        db.update("""
                INSERT INTO memory.agent_amc_clear_snapshots(snapshot_id, expires_at)
                VALUES (?, CURRENT_TIMESTAMP + INTERVAL '15 minutes')
                """, id);
        int count = db.update("""
                INSERT INTO memory.agent_amc_clear_items(snapshot_id, run_id)
                SELECT ?, r.run_id
                """ + MissionQueries.RUNS + "WHERE " + MissionQueries.AMC_VISIBLE
                + " AND " + MissionQueries.TERMINAL, id);
        return new Preview(id, count);
    }

    @Transactional
    public Confirmation confirm(UUID id) {
        var snapshots = db.query("""
                SELECT hidden_count FROM memory.agent_amc_clear_snapshots
                WHERE snapshot_id = ? AND expires_at > CURRENT_TIMESTAMP FOR UPDATE
                """, (rs, row) -> rs.getObject("hidden_count", Integer.class), id);
        if (snapshots.isEmpty()) throw new MissionException(404, "CLEAR_SNAPSHOT_NOT_FOUND");
        Integer previous = snapshots.getFirst();
        if (previous != null) return new Confirmation(previous);
        int count = db.update("""
                UPDATE memory.agent_runs r SET amc_hidden_at = CURRENT_TIMESTAMP
                FROM memory.agent_amc_clear_items i, memory.agent_sessions s
                WHERE i.snapshot_id = ? AND i.run_id = r.run_id AND s.session_id = r.session_id
                AND
                """ + MissionQueries.AMC_VISIBLE + " AND " + MissionQueries.TERMINAL, id);
        db.update("UPDATE memory.agent_amc_clear_snapshots SET hidden_count = ? WHERE snapshot_id = ?", count, id);
        db.update("DELETE FROM memory.agent_amc_clear_items WHERE snapshot_id = ?", id);
        return new Confirmation(count);
    }

    @Scheduled(fixedDelay = 900_000, initialDelay = 900_000)
    public void expire() {
        db.update("DELETE FROM memory.agent_amc_clear_snapshots WHERE expires_at <= CURRENT_TIMESTAMP");
    }
}
