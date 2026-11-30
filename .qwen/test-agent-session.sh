#!/bin/bash
# Тестовый скрипт для демонстрации работы AMC сессии агента

set -euo pipefail

PROJECT_ROOT="/home/andreyz/IdeaProjects/CODEX/Leader-Role-Framework"
REPORTER="$PROJECT_ROOT/.qwen/local-reporter.sh"
SPOLL_DIR="$PROJECT_ROOT/.qwen/spool"
LOG_FILE="$SPOLL_DIR/test-session.log"

# Цвета для вывода
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log() {
    local level="$1"
    shift
    local msg="$*"
    local timestamp
    timestamp=$(date '+%Y-%m-%d %H:%M:%S')
    echo "[$timestamp] [$level] $msg" | tee -a "$LOG_FILE"
}

# Имитация сессии агента Qwen Code
simulate_agent_session() {
    local session_id="test-session-$(date +%s)"
    local event_counter=0
    
    log "INFO" "${BLUE}=== Начало тестовой сессии агента ===${NC}"
    log "INFO" "Session ID: $session_id"
    
    # Создаём директорию для спула этой сессии
    mkdir -p "$SPOLL_DIR/$session_id"
    
    # 1. SESSION_START
    event_counter=$((event_counter + 1))
    local evt_id="evt-$(printf '%03d' $event_counter)"
    cat > "$SPOLL_DIR/$session_id/event-$evt_id.json" << EOF
{
    "schemaVersion": 1,
    "eventId": "$evt_id",
    "eventType": "SESSION_START",
    "sessionId": "$session_id",
    "timestamp": "$(date -Iseconds)",
    "payload": {
        "agentType": "qwen-code",
        "project": "CODEX Leader Role Framework",
        "workspaceId": "test-workspace"
    }
}
EOF
    log "INFO" "${GREEN}[EVENT] SESSION_START${NC}"
    cat "$SPOLL_DIR/$session_id/event-$evt_id.json" | jq '.'
    
    # 2. TASK_START (пользовательский запрос)
    sleep 1
    event_counter=$((event_counter + 1))
    evt_id="evt-$(printf '%03d' $event_counter)"
    cat > "$SPOLL_DIR/$session_id/event-$evt_id.json" << EOF
{
    "schemaVersion": 1,
    "eventId": "$evt_id",
    "eventType": "TASK_START",
    "sessionId": "$session_id",
    "runId": "run-001",
    "sequence": 2,
    "timestamp": "$(date -Iseconds)",
    "payload": {
        "prompt": "Проанализируй проект и покажи структуру агентов"
    }
}
EOF
    log "INFO" "${GREEN}[EVENT] TASK_START${NC}"
    cat "$SPOLL_DIR/$session_id/event-$evt_id.json" | jq '.'
    
    # 3. TASK_PROGRESS (использование инструментов)
    sleep 1
    event_counter=$((event_counter + 1))
    evt_id="evt-$(printf '%03d' $event_counter)"
    cat > "$SPOLL_DIR/$session_id/event-$evt_id.json" << EOF
{
    "schemaVersion": 1,
    "eventId": "$evt_id",
    "eventType": "TASK_PROGRESS",
    "sessionId": "$session_id",
    "runId": "run-001",
    "sequence": 3,
    "timestamp": "$(date -Iseconds)",
    "payload": {
        "lastActivity": "Анализ структуры проекта через glob и grep_search",
        "toolsUsed": ["glob", "grep_search", "read_file"]
    }
}
EOF
    log "INFO" "${GREEN}[EVENT] TASK_PROGRESS${NC}"
    cat "$SPOLL_DIR/$session_id/event-$evt_id.json" | jq '.'
    
    # 4. ACTION_REQUIRED (нужно действие)
    sleep 1
    event_counter=$((event_counter + 1))
    evt_id="evt-$(printf '%03d' $event_counter)"
    cat > "$SPOLL_DIR/$session_id/event-$evt_id.json" << EOF
{
    "schemaVersion": 1,
    "eventId": "$evt_id",
    "eventType": "ACTION_REQUIRED",
    "sessionId": "$session_id",
    "runId": "run-001",
    "sequence": 4,
    "timestamp": "$(date -Iseconds)",
    "payload": {
        "question": "Какую конфигурацию AMC использовать?",
        "nextAction": "Пользователь должен выбрать: local-reporter или remote-api"
    }
}
EOF
    log "INFO" "${GREEN}[EVENT] ACTION_REQUIRED${NC}"
    cat "$SPOLL_DIR/$session_id/event-$evt_id.json" | jq '.'
    
    # 5. TASK_COMPLETE (завершение)
    sleep 1
    event_counter=$((event_counter + 1))
    evt_id="evt-$(printf '%03d' $event_counter)"
    cat > "$SPOLL_DIR/$session_id/event-$evt_id.json" << EOF
{
    "schemaVersion": 1,
    "eventId": "$evt_id",
    "eventType": "TASK_COMPLETE",
    "sessionId": "$session_id",
    "runId": "run-001",
    "sequence": 5,
    "timestamp": "$(date -Iseconds)",
    "payload": {
        "summary": "Тестовая сессия агента завершена успешно. Создано 5 событий AMC.",
        "nextAction": "Просмотреть результаты в дашборде",
        "artifactPaths": [
            "$SPOLL_DIR/$session_id/event-evt-001.json",
            "$SPOLL_DIR/$session_id/event-evt-002.json",
            "$SPOLL_DIR/$session_id/event-evt-003.json",
            "$SPOLL_DIR/$session_id/event-evt-004.json",
            "$SPOLL_DIR/$session_id/event-evt-005.json"
        ]
    }
}
EOF
    log "INFO" "${GREEN}[EVENT] TASK_COMPLETE${NC}"
    cat "$SPOLL_DIR/$session_id/event-$evt_id.json" | jq '.'
    
    # 6. HEARTBEAT (проверка жизни)
    sleep 1
    event_counter=$((event_counter + 1))
    evt_id="evt-$(printf '%03d' $event_counter)"
    cat > "$SPOLL_DIR/$session_id/event-$evt_id.json" << EOF
{
    "schemaVersion": 1,
    "eventId": "$evt_id",
    "eventType": "HEARTBEAT",
    "sessionId": "$session_id",
    "timestamp": "$(date -Iseconds)",
    "payload": {
        "liveness": true,
        "lastRunId": "run-001"
    }
}
EOF
    log "INFO" "${GREEN}[EVENT] HEARTBEAT${NC}"
    cat "$SPOLL_DIR/$session_id/event-$evt_id.json" | jq '.'
    
    # 7. SESSION_END (завершение сессии)
    sleep 1
    event_counter=$((event_counter + 1))
    evt_id="evt-$(printf '%03d' $event_counter)"
    cat > "$SPOLL_DIR/$session_id/event-$evt_id.json" << EOF
{
    "schemaVersion": 1,
    "eventId": "$evt_id",
    "eventType": "SESSION_END",
    "sessionId": "$session_id",
    "timestamp": "$(date -Iseconds)",
    "payload": {
        "outcome": "success",
        "totalEvents": $event_counter,
        "durationSeconds": 7
    }
}
EOF
    log "INFO" "${GREEN}[EVENT] SESSION_END${NC}"
    cat "$SPOLL_DIR/$session_id/event-$evt_id.json" | jq '.'
    
    log "INFO" "${BLUE}=== Тестовая сессия завершена ===${NC}"
    log "INFO" "Все события сохранены в: $SPOLL_DIR/$session_id/"
    log "INFO" "Просмотреть все события: ls -la $SPOLL_DIR/$session_id/"
}

# Запуск симуляции
simulate_agent_session
