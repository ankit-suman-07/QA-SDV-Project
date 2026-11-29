package com.ankit.sdv.backend.rollover;

import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import static java.nio.file.StandardCopyOption.ATOMIC_MOVE;
import static java.nio.file.StandardCopyOption.REPLACE_EXISTING;
import static java.nio.file.StandardOpenOption.*;

final class RolloverStore implements AutoCloseable {
    static final Set<String> VEHICLES = Set.of("vehicle-001", "vehicle-002", "vehicle-003");
    static final long MAX_GENERATION = (1L << 53) - 1;
    static final JsonMapper JSON = JsonMapper.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS).build();

    enum State { AUTHORIZED, CLAIMED, ACTIVATED, EXPIRED }

    public record Session(String sessionId, long sessionGeneration) {
        public Session {
            if (sessionId == null || sessionId.isBlank() || !sessionId.equals(sessionId.strip())
                    || sessionId.codePoints().anyMatch(c -> c >= 0xd800 && c <= 0xdfff)
                    || sessionGeneration < 1 || sessionGeneration > MAX_GENERATION) {
                throw error(HttpStatus.BAD_REQUEST, "Invalid session");
            }
        }
    }

    public record Decision(String vehicleId, String requestId, String authorizationId,
                           Session predecessor, Session successor, Instant issuedAt, Instant expiresAt, State state) {
        Decision withState(State next) {
            return new Decision(vehicleId, requestId, authorizationId, predecessor, successor, issuedAt, expiresAt, next);
        }
    }

    record Result(Decision decision, boolean created) {}
    record Snapshot(Map<String, Session> sessions, Map<String, Decision> decisions) {
        Snapshot {
            sessions = Map.copyOf(sessions);
            decisions = Map.copyOf(decisions);
        }
    }

    private final Path path;
    private final Clock clock;
    private final Duration ttl;
    private final FileChannel channel;
    private final FileLock lock;
    private Snapshot snapshot;
    private boolean unavailable;

    RolloverStore(Path journal, Clock clock, Duration ttl) throws IOException {
        path = journal.toAbsolutePath().normalize();
        this.clock = clock;
        this.ttl = ttl;
        channel = FileChannel.open(path.resolveSibling(path.getFileName() + ".lock"), CREATE, WRITE);
        try {
            lock = channel.tryLock();
            if (lock == null) throw new IOException("Rollover journal already in use");
            snapshot = JSON.readValue(Files.readAllBytes(path), Snapshot.class);
            validateSnapshot(snapshot);
        } catch (IOException | RuntimeException failure) {
            channel.close();
            throw failure;
        }
    }

    private static void validateSnapshot(Snapshot loaded) throws IOException {
        if (!loaded.sessions().keySet().equals(VEHICLES)) throw new IOException("Invalid rollover journal vehicles");
        for (String vehicle : VEHICLES) {
            Session current = loaded.sessions().get(vehicle);
            var chain = new java.util.TreeMap<Long, Decision>();
            int pending = 0;
            for (var entry : loaded.decisions().entrySet()) {
                var decision = entry.getValue();
                if (!VEHICLES.contains(decision.vehicleId())
                        || !entry.getKey().equals(key(decision.vehicleId(), decision.requestId()))
                        || !canonicalId(decision.requestId()) || !canonicalId(decision.authorizationId())
                        || !decision.expiresAt().isAfter(decision.issuedAt())
                        || decision.successor().sessionGeneration() != decision.predecessor().sessionGeneration() + 1
                        || decision.successor().sessionId().equals(decision.predecessor().sessionId())) {
                    throw new IOException("Invalid rollover journal decision");
                }
                if (!decision.vehicleId().equals(vehicle)) continue;
                switch (decision.state()) {
                    case ACTIVATED -> {
                        if (chain.put(decision.predecessor().sessionGeneration(), decision) != null) {
                            throw new IOException("Conflicting rollover activation history");
                        }
                    }
                    case AUTHORIZED, CLAIMED -> {
                        if (++pending > 1 || !decision.predecessor().equals(current)) {
                            throw new IOException("Invalid pending rollover");
                        }
                    }
                    case EXPIRED -> { }
                }
            }
            Session previous = null;
            long generation = 1;
            for (Decision activated : chain.values()) {
                if (activated.predecessor().sessionGeneration() != generation++
                        || (previous != null && !previous.equals(activated.predecessor()))) {
                    throw new IOException("Incomplete rollover activation history");
                }
                previous = activated.successor();
            }
            if (current.sessionGeneration() != generation || (previous != null && !current.equals(previous))) {
                throw new IOException("Current session does not match rollover history");
            }
        }
    }

    synchronized Result request(String vehicle, String id, Session predecessor) {
        Instant now = clock.instant();
        refresh(now);
        String key = key(vehicle, id);
        Decision previous = snapshot.decisions().get(key);
        if (previous != null) {
            if (!previous.predecessor().equals(predecessor)) throw conflict();
            return new Result(previous, false);
        }
        if (!predecessor.equals(snapshot.sessions().get(vehicle))
                || predecessor.sessionGeneration() == MAX_GENERATION
                || snapshot.decisions().values().stream().anyMatch(d -> d.vehicleId().equals(vehicle)
                    && (d.state() == State.AUTHORIZED || d.state() == State.CLAIMED))) {
            throw conflict();
        }
        Decision decision = new Decision(vehicle, id, UUID.randomUUID().toString(), predecessor,
                new Session(UUID.randomUUID().toString(), predecessor.sessionGeneration() + 1),
                now, now.plus(ttl), State.AUTHORIZED);
        replace(decision, snapshot.sessions());
        return new Result(decision, true);
    }

    synchronized Decision read(String vehicle, String id) {
        refresh(clock.instant());
        return lookup(vehicle, id);
    }

    synchronized Decision claim(String vehicle, String id, String authorizationId) {
        Decision decision = read(vehicle, id);
        if (!decision.authorizationId().equals(authorizationId)) throw conflict();
        return switch (decision.state()) {
            case EXPIRED -> throw error(HttpStatus.GONE, "Authorization expired before claim");
            case CLAIMED, ACTIVATED -> decision;
            case AUTHORIZED -> replace(decision.withState(State.CLAIMED), snapshot.sessions());
        };
    }

    synchronized Decision confirm(String vehicle, String id, String authorizationId, Session successor) {
        Decision decision = read(vehicle, id);
        if (!decision.authorizationId().equals(authorizationId) || !decision.successor().equals(successor)) throw conflict();
        if (decision.state() == State.ACTIVATED) return decision;
        if (decision.state() != State.CLAIMED || !decision.predecessor().equals(snapshot.sessions().get(vehicle))) {
            throw conflict();
        }
        var sessions = new LinkedHashMap<>(snapshot.sessions());
        sessions.put(vehicle, successor);
        return replace(decision.withState(State.ACTIVATED), sessions);
    }

    private Decision lookup(String vehicle, String id) {
        Decision decision = snapshot.decisions().get(key(vehicle, id));
        if (decision == null) throw error(HttpStatus.NOT_FOUND, "Unknown authorization request");
        return decision;
    }

    private void refresh(Instant now) {
        if (unavailable) throw error(HttpStatus.SERVICE_UNAVAILABLE, "Rollover journal requires recovery");
        var refreshed = new LinkedHashMap<>(snapshot.decisions());
        refreshed.replaceAll((key, d) -> d.state() == State.AUTHORIZED && !now.isBefore(d.expiresAt())
                ? d.withState(State.EXPIRED) : d);
        if (!refreshed.equals(snapshot.decisions())) save(new Snapshot(snapshot.sessions(), refreshed));
    }

    private Decision replace(Decision decision, Map<String, Session> sessions) {
        var decisions = new LinkedHashMap<>(snapshot.decisions());
        decisions.put(key(decision.vehicleId(), decision.requestId()), decision);
        save(new Snapshot(sessions, decisions));
        return decision;
    }

    private void save(Snapshot next) {
        Path temp = null;
        try {
            temp = Files.createTempFile(path.getParent(), ".rollover-", ".tmp");
            try (var file = FileChannel.open(temp, WRITE)) {
                var bytes = ByteBuffer.wrap(JSON.writeValueAsBytes(next));
                while (bytes.hasRemaining()) file.write(bytes);
                file.force(true);
            }
            Files.move(temp, path, ATOMIC_MOVE, REPLACE_EXISTING);
            try (var directory = FileChannel.open(path.getParent(), READ)) {
                directory.force(true);
            }
            snapshot = next;
        } catch (IOException | RuntimeException failure) {
            unavailable = true;
            throw error(HttpStatus.SERVICE_UNAVAILABLE, "Rollover journal requires recovery");
        } finally {
            if (temp != null) {
                try { Files.deleteIfExists(temp); } catch (IOException ignored) { /* restart reconciles the journal */ }
            }
        }
    }

    static boolean canonicalId(String id) {
        try {
            return id != null && UUID.fromString(id).toString().equals(id);
        } catch (IllegalArgumentException invalid) {
            return false;
        }
    }

    private static String key(String vehicle, String id) { return vehicle + "/" + id; }
    private static ResponseStatusException conflict() { return error(HttpStatus.CONFLICT, "Conflicting rollover"); }
    static ResponseStatusException error(HttpStatus status, String reason) {
        return new ResponseStatusException(status, reason);
    }

    @Override public void close() throws IOException {
        try (channel) { lock.release(); }
    }
}
