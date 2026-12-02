ALTER TABLE memory.agent_runs ADD COLUMN amc_hidden_at TIMESTAMP WITH TIME ZONE;

CREATE TABLE memory.agent_amc_clear_snapshots (
    snapshot_id UUID PRIMARY KEY,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    hidden_count INTEGER
);

CREATE TABLE memory.agent_amc_clear_items (
    snapshot_id UUID NOT NULL REFERENCES memory.agent_amc_clear_snapshots(snapshot_id) ON DELETE CASCADE,
    run_id VARCHAR(128) NOT NULL REFERENCES memory.agent_runs(run_id) ON DELETE CASCADE,
    PRIMARY KEY (snapshot_id, run_id)
);

CREATE INDEX agent_amc_clear_items_run_idx ON memory.agent_amc_clear_items(run_id);
