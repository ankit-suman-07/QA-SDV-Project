package com.ankit.sdv.backend.rollover;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.JsonNode;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashSet;
import java.util.Set;

import static com.ankit.sdv.backend.rollover.RolloverStore.error;

@RestController
@ConditionalOnProperty(name = "sdv.v2.rollover.enabled", havingValue = "true")
@RequestMapping("/internal/v2/rollover/v1/vehicles/{vehicleId}/authorizations")
class RolloverController {
    private enum Role { PUBLISHER, INGRESS, EITHER }

    private final RolloverStore store;
    private final RolloverSettings settings;

    RolloverController(RolloverStore store, RolloverSettings settings) {
        this.store = store;
        this.settings = settings;
    }

    @PostMapping(consumes = MediaType.APPLICATION_JSON_VALUE)
    ResponseEntity<RolloverStore.Decision> request(@PathVariable String vehicleId,
            @RequestHeader(value = "Authorization", required = false) String credential, @RequestBody byte[] body) {
        authorize(credential, vehicleId, Role.PUBLISHER);
        var payload = parse(body, "requestId", "predecessor");
        var result = store.request(vehicleId, id(payload.get("requestId")), session(payload.get("predecessor")));
        return ResponseEntity.status(result.created() ? HttpStatus.CREATED : HttpStatus.OK).body(result.decision());
    }

    @GetMapping("/{requestId}")
    RolloverStore.Decision read(@PathVariable String vehicleId, @PathVariable String requestId,
            @RequestHeader(value = "Authorization", required = false) String credential) {
        authorize(credential, vehicleId, Role.EITHER);
        return store.read(vehicleId, requireId(requestId));
    }

    @PostMapping(path = "/{requestId}/claim", consumes = MediaType.APPLICATION_JSON_VALUE)
    RolloverStore.Decision claim(@PathVariable String vehicleId, @PathVariable String requestId,
            @RequestHeader(value = "Authorization", required = false) String credential, @RequestBody byte[] body) {
        authorize(credential, vehicleId, Role.INGRESS);
        return store.claim(vehicleId, requireId(requestId), id(parse(body, "authorizationId").get("authorizationId")));
    }

    @PostMapping(path = "/{requestId}/confirm", consumes = MediaType.APPLICATION_JSON_VALUE)
    RolloverStore.Decision confirm(@PathVariable String vehicleId, @PathVariable String requestId,
            @RequestHeader(value = "Authorization", required = false) String credential, @RequestBody byte[] body) {
        authorize(credential, vehicleId, Role.INGRESS);
        var payload = parse(body, "authorizationId", "successor");
        return store.confirm(vehicleId, requireId(requestId), id(payload.get("authorizationId")), session(payload.get("successor")));
    }

    private void authorize(String credential, String vehicle, Role required) {
        if (credential == null) throw error(HttpStatus.UNAUTHORIZED, "Rollover authentication required");
        byte[] supplied = credential.getBytes(StandardCharsets.UTF_8);
        boolean recognized = false;
        boolean permitted = false;
        for (String registered : RolloverStore.VEHICLES) {
            boolean publisher = matches(settings.publisherTokens().get(registered), supplied);
            boolean ingress = matches(settings.ingressTokens().get(registered), supplied);
            recognized |= publisher || ingress;
            permitted |= registered.equals(vehicle)
                    && ((required != Role.INGRESS && publisher) || (required != Role.PUBLISHER && ingress));
        }
        if (!recognized) throw error(HttpStatus.UNAUTHORIZED, "Rollover authentication required");
        if (!RolloverStore.VEHICLES.contains(vehicle)) throw error(HttpStatus.NOT_FOUND, "Unknown vehicle");
        if (!permitted) throw error(HttpStatus.FORBIDDEN, "Rollover credential outside its scope");
    }

    private static boolean matches(String token, byte[] supplied) {
        return MessageDigest.isEqual(("Bearer " + token).getBytes(StandardCharsets.UTF_8), supplied);
    }

    private static JsonNode parse(byte[] body, String... fields) {
        if (body.length > 65536) throw malformed();
        try {
            return exact(RolloverStore.JSON.readTree(body), fields);
        } catch (JacksonException invalid) {
            throw malformed();
        }
    }

    private static JsonNode exact(JsonNode node, String... fields) {
        if (node == null || !node.isObject() || !new HashSet<>(node.propertyNames()).equals(Set.of(fields))) {
            throw malformed();
        }
        return node;
    }

    private static RolloverStore.Session session(JsonNode payload) {
        exact(payload, "sessionId", "sessionGeneration");
        var name = payload.get("sessionId");
        var generation = payload.get("sessionGeneration");
        if (!name.isTextual() || !generation.isIntegralNumber() || !generation.canConvertToLong()) throw malformed();
        return new RolloverStore.Session(name.asText(), generation.asLong());
    }

    private static String id(JsonNode node) {
        if (!node.isTextual()) throw malformed();
        return requireId(node.asText());
    }

    private static String requireId(String id) {
        if (!RolloverStore.canonicalId(id)) throw malformed();
        return id;
    }

    private static org.springframework.web.server.ResponseStatusException malformed() {
        return error(HttpStatus.BAD_REQUEST, "Invalid rollover payload");
    }
}
