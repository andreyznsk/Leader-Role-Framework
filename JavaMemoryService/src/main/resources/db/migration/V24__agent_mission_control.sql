CREATE TABLE memory.agent_sessions (
    session_id VARCHAR(128) PRIMARY KEY,
    agent_type VARCHAR(100),
    project VARCHAR(200),
    workspace_id VARCHAR(128),
    branch VARCHAR(200),
    started_at TIMESTAMP WITH TIME ZONE,
    last_seen_at TIMESTAMP WITH TIME ZONE,
    ended_at TIMESTAMP WITH TIME ZONE,
    heartbeat_supported BOOLEAN NOT NULL,
    last_sequence BIGINT NOT NULL,
    purged BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE memory.agent_runs (
    run_id VARCHAR(128) PRIMARY KEY,
    session_id VARCHAR(128) NOT NULL REFERENCES memory.agent_sessions(session_id),
    initial_prompt TEXT,
    started_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    ended_at TIMESTAMP WITH TIME ZONE,
    status VARCHAR(16) NOT NULL,
    summary TEXT,
    last_activity TEXT,
    next_action TEXT,
    resume_context TEXT,
    acknowledged_at TIMESTAMP WITH TIME ZONE,
    UNIQUE (session_id, run_id)
);

CREATE TABLE memory.agent_events (
    event_id VARCHAR(128) PRIMARY KEY,
    session_id VARCHAR(128) NOT NULL REFERENCES memory.agent_sessions(session_id),
    run_id VARCHAR(128),
    sequence BIGINT NOT NULL,
    event_type VARCHAR(32),
    occurred_at TIMESTAMP WITH TIME ZONE,
    received_at TIMESTAMP WITH TIME ZONE,
    payload TEXT,
    fingerprint CHAR(64) NOT NULL,
    UNIQUE (session_id, sequence),
    FOREIGN KEY (session_id, run_id) REFERENCES memory.agent_runs(session_id, run_id)
);

CREATE INDEX agent_sessions_project_idx ON memory.agent_sessions(project, agent_type);
CREATE INDEX agent_sessions_retention_idx ON memory.agent_sessions(ended_at);
CREATE INDEX agent_runs_session_idx ON memory.agent_runs(session_id, started_at);
CREATE INDEX agent_runs_status_idx ON memory.agent_runs(status, updated_at);
CREATE INDEX agent_runs_started_idx ON memory.agent_runs(started_at);
CREATE INDEX agent_events_run_idx ON memory.agent_events(run_id, sequence);
