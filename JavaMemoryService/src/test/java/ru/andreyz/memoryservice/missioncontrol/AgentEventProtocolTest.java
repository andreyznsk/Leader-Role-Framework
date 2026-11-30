package ru.andreyz.memoryservice.missioncontrol;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.junit.jupiter.api.Test;
import org.springframework.core.io.ClassPathResource;

import java.nio.charset.StandardCharsets;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class AgentEventProtocolTest {
    private final ObjectMapper mapper = new ObjectMapper();

    @Test
    void sharedFixtures() throws Exception {
        var protocol = new AgentEventProtocol(mapper);
        for (JsonNode fixture : fixtures("valid")) {
            assertEquals(fixture.get("eventType").asText(),
                    protocol.parse(mapper.writeValueAsBytes(fixture)).type().name());
        }
        for (JsonNode fixture : fixtures("invalid")) {
            assertThrows(MissionException.class, () -> protocol.parse(mapper.writeValueAsBytes(fixture)),
                    fixture::toString);
        }
    }

    @Test
    void replayIgnoresObjectOrderAndOffsetRepresentation() throws Exception {
        var protocol = new AgentEventProtocol(mapper);
        ObjectNode source = (ObjectNode) fixtures("valid").get(0);
        var original = protocol.parse(mapper.writeValueAsBytes(source));
        source.put("timestamp", "2026-11-28T03:15:00Z");
        JsonNode payload = source.remove("payload");
        var reordered = mapper.createObjectNode().set("payload", payload);
        ((ObjectNode) reordered).setAll(source);
        assertEquals(original.fingerprint(), protocol.parse(mapper.writeValueAsBytes(reordered)).fingerprint());
        assertThrows(MissionException.class, () -> protocol.parse((source + "{}").getBytes(StandardCharsets.UTF_8)));
    }

    private JsonNode fixtures(String kind) throws Exception {
        try (var in = new ClassPathResource("missioncontrol/" + kind + ".json").getInputStream()) {
            return mapper.readTree(in);
        }
    }
}
