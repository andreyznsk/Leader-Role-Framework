ALTER TABLE memory.agent_sessions
    ADD COLUMN session_role VARCHAR(5) CHECK (session_role IN ('ROOT', 'CHILD'));
