package ru.andreyz.memoryservice.missioncontrol;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.io.IOException;
import java.time.LocalDate;
import java.util.Map;

@RestController
@RequestMapping("/api/agents")
class MissionController {
    private final AgentEventProtocol protocol;
    private final MissionIngest ingest;
    private final MissionQueries queries;

    MissionController(AgentEventProtocol protocol, MissionIngest ingest, MissionQueries queries) {
        this.protocol = protocol;
        this.ingest = ingest;
        this.queries = queries;
    }

    @PostMapping(value = "/events", consumes = "application/json")
    Map<String, String> ingest(HttpServletRequest request) throws IOException {
        byte[] body = request.getInputStream().readNBytes(AgentEventProtocol.MAX_BYTES + 1);
        if (body.length > AgentEventProtocol.MAX_BYTES) throw new MissionException(413, "BODY_TOO_LARGE");
        AgentEvent event = protocol.parse(body);
        try {
            ingest.ingest(event);
        } catch (DuplicateKeyException e) {
            // A competing session may have committed the globally unique event ID.
            ingest.ingest(event);
        }
        return Map.of("eventId", event.eventId());
    }

    @GetMapping("/sessions")
    MissionQueries.Page<MissionQueries.Session> sessions(@RequestParam(defaultValue = "0") int page,
                                                        @RequestParam(defaultValue = "25") int size) {
        validatePage(page, size);
        return queries.sessions(page, size);
    }

    @GetMapping("/runs")
    MissionQueries.Page<MissionQueries.Run> runs(@RequestParam(required = false) String project,
                                                @RequestParam(required = false) String agent,
                                                @RequestParam(required = false) String status,
                                                @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate from,
                                                @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate to,
                                                @RequestParam(defaultValue = "0") int page,
                                                @RequestParam(defaultValue = "25") int size) {
        validatePage(page, size);
        if ((project != null && project.length() > 400) || (agent != null && agent.length() > 200)
                || (from != null && (from.getYear() < 1 || from.getYear() > 9999))
                || (to != null && (to.getYear() < 1 || to.getYear() > 9999))) {
            throw new MissionException(400, "INVALID_FILTER");
        }
        return queries.runs(project, agent, status, from, to, page, size);
    }

    @GetMapping("/counts")
    MissionQueries.Counts counts() {
        return queries.counts();
    }

    @GetMapping("/runs/{id}")
    MissionQueries.Run run(@PathVariable String id) {
        return queries.run(id);
    }

    @GetMapping("/runs/{id}/events")
    MissionQueries.Page<MissionQueries.Event> events(@PathVariable String id,
                                                     @RequestParam(defaultValue = "0") int page,
                                                     @RequestParam(defaultValue = "25") int size) {
        validatePage(page, size);
        return queries.events(id, page, size);
    }

    @PostMapping("/runs/{id}/acknowledge")
    ResponseEntity<Void> acknowledge(@PathVariable String id) {
        queries.acknowledge(id);
        return ResponseEntity.noContent().build();
    }

    @ExceptionHandler(MissionException.class)
    ResponseEntity<Map<String, Object>> handle(MissionException exception) {
        return ResponseEntity.status(exception.status).body(exception.body);
    }

    @ExceptionHandler(DuplicateKeyException.class)
    ResponseEntity<Map<String, String>> handleDuplicate() {
        return ResponseEntity.status(409).body(Map.of("code", "EVENT_CONFLICT"));
    }

    private static void validatePage(int page, int size) {
        if (page < 0 || size < 1 || size > 100) throw new MissionException(400, "INVALID_PAGE");
    }
}
