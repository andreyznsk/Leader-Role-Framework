package ru.andreyz.memoryservice.missioncontrol;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.stereotype.Component;

@Component
public class MissionBadge {
    private final MissionQueries queries;

    MissionBadge(MissionQueries queries) {
        this.queries = queries;
    }

    public long count(HttpServletRequest request) {
        return MissionAccessFilter.browserAllowed(request) ? queries.actionable() : 0;
    }
}
