package ru.andreyz.memoryservice.missioncontrol;

import com.fasterxml.jackson.databind.JsonNode;

import java.time.OffsetDateTime;

record AgentEvent(String eventId, Type type, String sessionId, String runId,
                  long sequence, OffsetDateTime timestamp, JsonNode payload, String fingerprint) {
    enum Type {
        SESSION_START, TASK_START, TASK_PROGRESS, ACTION_REQUIRED, TASK_RESUME,
        TASK_COMPLETE, TASK_FAILED, TASK_STOPPED, TASK_CANCELLED, HEARTBEAT, SESSION_END, SUBAGENT_ACTIVITY
    }

    String text(String key) {
        return payload.path(key).asText(null);
    }
}
