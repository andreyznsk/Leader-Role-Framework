package ru.andreyz.memoryservice.missioncontrol;

import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.HexFormat;
import java.util.TreeMap;

@Component
final class AgentEventProtocol {
    static final int MAX_BYTES = 64 * 1024;
    private final ObjectMapper mapper;
    private final JsonNode schema;

    AgentEventProtocol(ObjectMapper mapper) throws IOException {
        this.mapper = mapper.copy()
                .enable(JsonParser.Feature.STRICT_DUPLICATE_DETECTION)
                .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
        try (var input = new ClassPathResource("missioncontrol/agent-event.json").getInputStream()) {
            schema = this.mapper.readTree(input);
        }
    }

    AgentEvent parse(byte[] body) {
        try {
            JsonNode document = mapper.readTree(body);
            validate(document, schema);
            String type = document.get("eventType").asText();
            for (JsonNode rule : schema.get("allOf")) {
                if (type.equals(rule.at("/if/properties/eventType/const").asText())) {
                    validate(document, rule.get("then"));
                    break;
                }
            }
            var timestamp = OffsetDateTime.parse(document.get("timestamp").asText())
                    .withOffsetSameInstant(ZoneOffset.UTC);
            var canonical = (ObjectNode) canonicalize(document);
            canonical.put("timestamp", timestamp.toString());
            var fingerprint = MessageDigest.getInstance("SHA-256").digest(mapper.writeValueAsBytes(canonical));
            return new AgentEvent(document.get("eventId").asText(), AgentEvent.Type.valueOf(type),
                    document.get("sessionId").asText(), document.path("runId").asText(null),
                    document.get("sequence").longValue(), timestamp, document.get("payload"),
                    HexFormat.of().formatHex(fingerprint));
        } catch (IOException | java.time.DateTimeException e) {
            throw invalid();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    // Validates the keywords used by the versioned, bundled lifecycle contract.
    private void validate(JsonNode value, JsonNode rule) {
        if (value == null || value.isNull() || value.isMissingNode()) throw invalid();
        if (rule.has("const") && !rule.get("const").equals(value)) throw invalid();
        if (rule.has("enum")) {
            boolean allowed = false;
            for (JsonNode option : rule.get("enum")) allowed |= option.equals(value);
            if (!allowed) throw invalid();
        }
        switch (rule.path("type").asText()) {
            case "object" -> { if (!value.isObject()) throw invalid(); }
            case "boolean" -> { if (!value.isBoolean()) throw invalid(); }
            case "integer" -> {
                if (!value.isIntegralNumber() || !value.canConvertToLong()
                        || value.longValue() < rule.get("minimum").longValue()
                        || value.longValue() > rule.get("maximum").longValue()) throw invalid();
            }
            case "string" -> {
                if (!value.isTextual()) throw invalid();
                String text = value.asText();
                if (text.codePointCount(0, text.length()) > rule.get("maxLength").asInt()
                        || (rule.has("minLength") && text.isBlank())
                        || text.indexOf(0) >= 0
                        || text.codePoints().anyMatch(point -> point >= 0xD800 && point <= 0xDFFF)
                        || (rule.has("pattern") && !text.matches(rule.get("pattern").asText()))) throw invalid();
            }
            case "array" -> {
                if (!value.isArray() || value.size() > rule.get("maxItems").asInt()) throw invalid();
                for (JsonNode item : value) validate(item, rule.get("items"));
            }
            default -> { }
        }
        for (JsonNode required : rule.path("required")) {
            if (!value.hasNonNull(required.asText())) throw invalid();
        }
        for (JsonNode prohibited : rule.path("not").path("required")) {
            if (value.has(prohibited.asText())) throw invalid();
        }
        JsonNode properties = rule.path("properties");
        if (value.isObject() && properties.isObject()) {
            value.fields().forEachRemaining(field -> {
                JsonNode property = properties.get(field.getKey());
                if (property != null) validate(field.getValue(), property);
                else if (!rule.path("additionalProperties").asBoolean(true)) throw invalid();
            });
        }
    }

    private JsonNode canonicalize(JsonNode node) {
        if (node.isObject()) {
            var sorted = new TreeMap<String, JsonNode>();
            node.fields().forEachRemaining(field -> sorted.put(field.getKey(), canonicalize(field.getValue())));
            return mapper.createObjectNode().setAll(sorted);
        }
        if (node.isArray()) {
            ArrayNode result = mapper.createArrayNode();
            node.forEach(item -> result.add(canonicalize(item)));
            return result;
        }
        return node;
    }

    private static MissionException invalid() {
        return new MissionException(400, "INVALID_EVENT");
    }
}
