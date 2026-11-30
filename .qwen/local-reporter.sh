#!/bin/bash
# Local Reporter для AMC — нормализует события агентов и отправляет на Memory API

set -euo pipefail

REPORTER_URL="${AMC_REPORTER_URL:-http://localhost:8082/api/agents/events}"
AUTH_HEADER="${AMC_AUTH_HEADER:-Authorization: Bearer ${AMC_TOKEN:-}}"

# Чтение stdin как JSON события
read_json_event() {
    cat
}

# Нормализация события и отправка на Memory API
normalize_and_send() {
    local raw_event="$1"
    
    # Парсинг типа события (упрощённо)
    local event_type
    event_type=$(echo "$raw_event" | jq -r '.type // empty' 2>/dev/null || echo "UNKNOWN")
    
    # Создание нормализованного события
    local normalized
    normalized=$(jq '{
        schemaVersion: 1,
        eventId: (.eventId // (now | strftime("%Y%m%d%H%M%S") + "-" + ((.sessionId // "") | length | tostring))),
        eventType: .type,
        sessionId: .sessionId,
        runId: .runId,
        sequence: .sequence,
        timestamp: (.timestamp // now | toIso8601String),
        payload: (
            if .payload then
                .payload | with_entries(select(.key | test("^(prompt|goal|summary|status|lastActivity|nextAction|question)$"; "i")))
            else {} end
        )
    }' <<< "$raw_event" 2>/dev/null || echo "{}")
    
    # Отправка на Memory API
    if [ -n "$normalized" ] && [ "$normalized" != "{}" ]; then
        curl -s -X POST \
            -H "$AUTH_HEADER" \
            -H "Content-Type: application/json" \
            -d "$normalized" \
            "$REPORTER_URL" \
            | jq '.'
    else
        echo '{"error": "Failed to normalize event"}'
        return 1
    fi
}

# Обработка stdin
if [ "${1:-}" = "--batch" ]; then
    # Batch режим — чтение по строкам
    while IFS= read -r line; do
        if [ -n "$line" ]; then
            normalize_and_send "$line"
        fi
    done
else
    # Single event режим
    normalize_and_send "$(cat)"
fi
