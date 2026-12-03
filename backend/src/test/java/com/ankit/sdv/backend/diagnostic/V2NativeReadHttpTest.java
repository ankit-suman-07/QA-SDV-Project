package com.ankit.sdv.backend.diagnostic;

import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringBootTest(properties = {"sdv.v2.actions.enabled=true", "sdv.v2.actions.poll-initial-delay=1h"})
@AutoConfigureMockMvc
class V2NativeReadHttpTest {
    private static final String ROOT = "/api/v2/diagnostics/vehicles/";
    private static final String TOKEN = "Bearer component-test";
    private static final AtomicInteger CALLS = new AtomicInteger();
    private static HttpServer provider;
    @TempDir static Path directory;
    @Autowired MockMvc mvc;

    @DynamicPropertySource
    static void settings(DynamicPropertyRegistry registry) throws Exception {
        var query = Files.writeString(directory.resolve("query"), """
                #!/bin/sh
                case "$2" in
                  vehicle-003) printf 'Error: DeadlineExceeded\n' >&2; exit 1 ;;
                  *) printf '{"vehicleId":"vehicle-001","requestId":"rpc-request","responseId":"rpc-response","availability":"AVAILABLE"}\n' ;;
                esac
                """);
        if (!query.toFile().setExecutable(true)) throw new IllegalStateException("Unable to make test query executable");
        Files.createDirectory(directory.resolve("vehicle-001"));
        Files.writeString(directory.resolve("vehicle-001/read-token"), "scoped-001\n");
        provider = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        provider.createContext("/api/v2/opensovd/vehicles/vehicle-001/faults", request -> {
            try (request) {
                CALLS.incrementAndGet();
                if (!"Bearer scoped-001".equals(request.getRequestHeaders().getFirst("Authorization"))) {
                    request.sendResponseHeaders(403, -1);
                    return;
                }
                var bytes = """
                        {"vehicleId":"vehicle-001","componentId":"flxc1000","items":[{"code":"F1D001"}]}
                        """.getBytes(StandardCharsets.UTF_8);
                request.sendResponseHeaders(200, bytes.length);
                request.getResponseBody().write(bytes);
            }
        });
        provider.start();
        registry.add("sdv.v2.actions.journal", () -> directory.resolve("actions.json").toString());
        registry.add("sdv.v2.actions.token", () -> "component-test");
        registry.add("sdv.v2.actions.native-reads.rpc-executable", query::toString);
        registry.add("sdv.v2.actions.native-reads.open-sovd-runtime", directory::toString);
        registry.add("sdv.v2.actions.native-reads.open-sovd-port", () -> provider.getAddress().getPort());
    }

    @AfterAll static void stop() { if (provider != null) provider.stop(0); }

    @Test void nativeReadsStayBehindAuthorizationAndValidateTargetAndFailures() throws Exception {
        mvc.perform(get(ROOT + "vehicle-001/faults")).andExpect(status().isUnauthorized());
        assertThat(CALLS).hasValue(0);
        mvc.perform(get(ROOT + "vehicle-001/faults").header("Authorization", TOKEN))
                .andExpect(status().isOk()).andExpect(jsonPath("$.items[0].code").value("F1D001"));
        assertThat(CALLS).hasValue(1);
        mvc.perform(get(ROOT + "vehicle-001/health").header("Authorization", TOKEN))
                .andExpect(status().isOk()).andExpect(jsonPath("$.responseId").value("rpc-response"));
        mvc.perform(get(ROOT + "vehicle-002/health").header("Authorization", TOKEN))
                .andExpect(status().isServiceUnavailable());
        mvc.perform(get(ROOT + "vehicle-003/health").header("Authorization", TOKEN))
                .andExpect(status().isGatewayTimeout());
        mvc.perform(get(ROOT + "vehicle-004/health").header("Authorization", TOKEN))
                .andExpect(status().isNotFound());
    }
}
