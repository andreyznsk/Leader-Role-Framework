package ru.andreyz.memoryservice.missioncontrol;

import java.util.Map;

final class MissionException extends RuntimeException {
    final int status;
    final Map<String, Object> body;

    MissionException(int status, String code) {
        this(status, Map.of("code", code));
    }

    MissionException(int status, Map<String, Object> body) {
        super((String) body.get("code"));
        this.status = status;
        this.body = body;
    }
}
