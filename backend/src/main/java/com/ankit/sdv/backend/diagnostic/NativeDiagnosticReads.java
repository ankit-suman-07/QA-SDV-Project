package com.ankit.sdv.backend.diagnostic;

import org.springframework.http.HttpStatus;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.JsonNode;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.List;
import java.util.concurrent.*;
import java.util.concurrent.locks.ReentrantLock;

import static com.ankit.sdv.backend.diagnostic.V2ActionTracker.error;

/** Calls the existing native clients from the trusted integration host. */
final class NativeDiagnosticReads implements AutoCloseable {
    private static final int MAX_BYTES = 65536;
    private static final int TIMEOUT_SECONDS = 4;
    private final ActionSettings.NativeReads settings;
    private final RestClient http;
    private final ExecutorService reads = Executors.newVirtualThreadPerTaskExecutor();
    private final List<ReentrantLock> rpcLocks = List.of(new ReentrantLock(), new ReentrantLock(), new ReentrantLock());

    NativeDiagnosticReads(ActionSettings.NativeReads settings, RestClient http) {
        this.settings = settings;
        this.http = http;
    }

    boolean enabled(HttpActionExecution.Diagnostic kind) {
        return settings != null && (kind == HttpActionExecution.Diagnostic.HEALTH
                ? settings.rpcExecutable() != null : settings.openSovdRuntime() != null);
    }

    JsonNode health(String vehicle) {
        validateVehicle(vehicle);
        var lock = rpcLocks.get(vehicle.charAt(vehicle.length() - 1) - '1');
        // Two clients with the same principal would displace each other on MQTT.
        if (!lock.tryLock()) throw unavailable();
        try {
            var process = new ProcessBuilder(settings.rpcExecutable().toString(), "query", vehicle)
                    .redirectErrorStream(true).start();
            try {
                return bounded(() -> {
                    var bytes = read(process.getInputStream());
                    if (process.waitFor() != 0) {
                        // The existing native query command emits this typed error on deadline.
                        if (new String(bytes, StandardCharsets.UTF_8).lines()
                                .anyMatch("Error: DeadlineExceeded"::equals)) throw timeout();
                        throw unavailable();
                    }
                    var result = projection(bytes, vehicle);
                    if (!text(result, "requestId") || !text(result, "responseId")
                            || result.get("requestId").equals(result.get("responseId"))) throw unavailable();
                    return result;
                });
            } finally {
                if (process.isAlive()) process.destroyForcibly();
            }
        } catch (IOException failure) {
            throw unavailable();
        } finally {
            lock.unlock();
        }
    }

    JsonNode faults(String vehicle) {
        validateVehicle(vehicle);
        return bounded(() -> {
            var tokenPath = settings.openSovdRuntime().resolve(vehicle).resolve("read-token");
            String token;
            try (var input = Files.newInputStream(tokenPath)) {
                token = new String(input.readNBytes(4097), StandardCharsets.UTF_8).stripTrailing();
            }
            if (!token.matches("[A-Za-z0-9._~-]{1,4096}")) throw unavailable();
            var uri = "http://127.0.0.1:" + settings.openSovdPort()
                    + "/api/v2/opensovd/vehicles/" + vehicle + "/faults";
            return http.get().uri(uri).headers(headers -> headers.setBearerAuth(token))
                    .exchange((request, response) -> {
                        if (response.getStatusCode().value() == 504) throw timeout();
                        if (response.getStatusCode().value() != 200) throw unavailable();
                        var result = projection(read(response.getBody()), vehicle);
                        if (!text(result, "componentId") || !result.path("items").isArray()) throw unavailable();
                        for (var item : result.path("items")) if (!text(item, "code")) throw unavailable();
                        return result;
                    });
        });
    }

    private static void validateVehicle(String vehicle) {
        if (!vehicle.matches("vehicle-00[123]")) throw error(HttpStatus.NOT_FOUND, "Unknown vehicle ID");
    }

    private static boolean text(JsonNode value, String field) {
        var node = value.path(field);
        return node.isTextual() && !node.asText().isBlank();
    }

    private static byte[] read(InputStream input) throws IOException {
        try (input) {
            var bytes = input.readNBytes(MAX_BYTES + 1);
            if (bytes.length > MAX_BYTES) throw unavailable();
            return bytes;
        }
    }

    private static JsonNode projection(byte[] bytes, String vehicle) {
        var result = HttpActionExecution.JSON.readTree(bytes);
        if (result == null || !result.isObject() || !vehicle.equals(result.path("vehicleId").asText())
                || result.has("boundary") || result.has("fixtureLabel")) throw unavailable();
        return result;
    }

    private <T> T bounded(Callable<T> read) {
        var work = reads.submit(read);
        try {
            return work.get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
        } catch (TimeoutException failure) {
            throw timeout();
        } catch (InterruptedException failure) {
            Thread.currentThread().interrupt();
            throw unavailable();
        } catch (ExecutionException failure) {
            if (failure.getCause() instanceof ResponseStatusException classified) throw classified;
            throw unavailable();
        } finally {
            if (!work.isDone()) work.cancel(true);
        }
    }

    private static ResponseStatusException unavailable() {
        return error(HttpStatus.SERVICE_UNAVAILABLE, "Native diagnostic service unavailable");
    }

    private static ResponseStatusException timeout() {
        return error(HttpStatus.GATEWAY_TIMEOUT, "Native diagnostic deadline exceeded");
    }

    @Override public void close() { reads.shutdownNow(); }
}
