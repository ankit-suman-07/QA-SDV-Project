package com.ankit.sdv.backend.rollover;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.Map;
import java.util.concurrent.Executors;

import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class RolloverTest {
    private static final String VEHICLE = "vehicle-001";
    private static final String OTHER = "vehicle-002";
    private static final String FIRST = "10000000-0000-4000-8000-000000000001";
    private static final String SECOND = "10000000-0000-4000-8000-000000000002";
    private static final String URL = "/internal/v2/rollover/v1/vehicles/" + VEHICLE + "/authorizations";
    private static final RolloverStore.Session INITIAL = new RolloverStore.Session("session-one", 1);
    @TempDir Path directory;

    private static final class TestClock extends Clock {
        Instant now = Instant.parse("2026-01-01T00:00:00Z");
        @Override public ZoneId getZone() { return ZoneOffset.UTC; }
        @Override public Clock withZone(ZoneId zone) { return Clock.fixed(now, zone); }
        @Override public Instant instant() { return now; }
    }

    private Path journal() throws Exception {
        Path file = directory.resolve("rollover.json");
        Files.write(file, RolloverStore.JSON.writeValueAsBytes(fixture().get("journal")));
        return file;
    }

    private tools.jackson.databind.JsonNode fixture() throws Exception {
        return RolloverStore.JSON.readTree(Files.readAllBytes(
                Path.of("../tests/fixtures/v2/rollover/authorization.json")));
    }

    @Test void configurationIsOptInAndBindsVehicleCredentials() throws Exception {
        var contexts = new ApplicationContextRunner()
                .withUserConfiguration(RolloverConfiguration.class)
                .withBean(Clock.class, TestClock::new);
        contexts.run(context -> assertTrue(context.getBeansOfType(RolloverStore.class).isEmpty()));
        contexts.withPropertyValues(
                "sdv.v2.rollover.enabled=true",
                "sdv.v2.rollover.journal=" + journal(),
                "sdv.v2.rollover.publisher-tokens.vehicle-001=p1",
                "sdv.v2.rollover.publisher-tokens.vehicle-002=p2",
                "sdv.v2.rollover.publisher-tokens.vehicle-003=p3",
                "sdv.v2.rollover.ingress-tokens.vehicle-001=i1",
                "sdv.v2.rollover.ingress-tokens.vehicle-002=i2",
                "sdv.v2.rollover.ingress-tokens.vehicle-003=i3")
                .run(context -> {
                    assertNull(context.getStartupFailure());
                    assertEquals(Duration.ofSeconds(60), context.getBean(RolloverSettings.class).ttl());
                    assertNotNull(context.getBean(RolloverStore.class));
                });
    }

    @Test void missingJournalAndConcurrentOpenFailClosed() throws Exception {
        var clock = new TestClock();
        var ttl = Duration.ofSeconds(60);
        assertThrows(java.io.IOException.class, () -> new RolloverStore(directory.resolve("missing"), clock, ttl));
        var file = journal();
        try (var store = new RolloverStore(file, clock, ttl)) {
            assertThrows(java.nio.channels.OverlappingFileLockException.class,
                    () -> new RolloverStore(file, clock, ttl));
        }
    }

    @Test void claimedTransitionSurvivesExpiryAndRestartAndConfirmsExactlyOnce() throws Exception {
        Path file = journal();
        var clock = new TestClock();
        RolloverStore.Decision decision;
        try (var store = new RolloverStore(file, clock, Duration.ofSeconds(60))) {
            decision = store.request(VEHICLE, FIRST, INITIAL).decision();
            assertEquals(2, decision.successor().sessionGeneration());
            assertFalse(store.request(VEHICLE, FIRST, INITIAL).created());
            assertThrows(org.springframework.web.server.ResponseStatusException.class, () -> store.confirm(VEHICLE, FIRST, decision.authorizationId(), decision.successor()));
            store.claim(VEHICLE, FIRST, decision.authorizationId());
        }
        clock.now = clock.now.plusSeconds(61);
        try (var store = new RolloverStore(file, clock, Duration.ofSeconds(60))) {
            assertEquals(RolloverStore.State.CLAIMED, store.read(VEHICLE, FIRST).state());
            assertEquals(RolloverStore.State.CLAIMED, store.claim(VEHICLE, FIRST, decision.authorizationId()).state());
            assertThrows(org.springframework.web.server.ResponseStatusException.class, () -> store.request(VEHICLE, SECOND, INITIAL));
            assertThrows(org.springframework.web.server.ResponseStatusException.class, () -> store.confirm(VEHICLE, FIRST, decision.authorizationId(), INITIAL));
            var confirmed = store.confirm(VEHICLE, FIRST, decision.authorizationId(), decision.successor());
            assertEquals(confirmed, store.confirm(VEHICLE, FIRST, decision.authorizationId(), decision.successor()));
            assertThrows(org.springframework.web.server.ResponseStatusException.class, () -> store.request(VEHICLE, SECOND, INITIAL));
            assertEquals(3, store.request(VEHICLE, SECOND, decision.successor()).decision().successor().sessionGeneration());
            assertThrows(org.springframework.web.server.ResponseStatusException.class, () -> store.read(OTHER, FIRST));
        }
    }

    @Test void concurrentRequestsHaveOneWinnerAndUnclaimedExpiryReleasesSlot() throws Exception {
        var clock = new TestClock();
        try (var store = new RolloverStore(journal(), clock, Duration.ofSeconds(60));
             var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            var gate = new java.util.concurrent.CountDownLatch(1);
            var first = executor.submit(() -> compete(store, gate, FIRST));
            var second = executor.submit(() -> compete(store, gate, SECOND));
            gate.countDown();
            var a = first.get();
            var b = second.get();
            assertTrue((a == null) ^ (b == null));
            var winner = a == null ? b : a;
            clock.now = clock.now.plusSeconds(60);
            assertThrows(org.springframework.web.server.ResponseStatusException.class, () -> store.claim(VEHICLE, winner.requestId(), winner.authorizationId()));
            assertEquals(RolloverStore.State.EXPIRED, store.read(VEHICLE, winner.requestId()).state());
            assertEquals(RolloverStore.State.AUTHORIZED, store.request(VEHICLE, a == null ? FIRST : SECOND, INITIAL).decision().state());
        }
    }

    private RolloverStore.Decision compete(RolloverStore store, java.util.concurrent.CountDownLatch gate, String id)
            throws InterruptedException {
        gate.await();
        try {
            return store.request(VEHICLE, id, INITIAL).decision();
        } catch (org.springframework.web.server.ResponseStatusException error) {
            assertEquals(409, error.getStatusCode().value());
            return null;
        }
    }

    @Test void httpAuthenticatesVehicleAndRoleAndValidatesJson() throws Exception {
        try (var store = new RolloverStore(journal(), new TestClock(), Duration.ofSeconds(60))) {
            var settings = new RolloverSettings(directory.resolve("rollover.json"), Duration.ofSeconds(60),
                    Map.of(VEHICLE, "publisher-one", OTHER, "publisher-two", "vehicle-003", "publisher-three"),
                    Map.of(VEHICLE, "ingress-one", OTHER, "ingress-two", "vehicle-003", "ingress-three"));
            MockMvc http = MockMvcBuilders.standaloneSetup(new RolloverController(store, settings)).build();
            String body = RolloverStore.JSON.writeValueAsString(fixture().get("request"));
            http.perform(post(URL).contentType("application/json").content(body)).andExpect(status().isUnauthorized());
            http.perform(post(URL).header("Authorization", "Bearer publisher-two").contentType("application/json")
                    .content(body)).andExpect(status().isForbidden());
            http.perform(post(URL).header("Authorization", "Bearer ingress-one").contentType("application/json")
                    .content(body)).andExpect(status().isForbidden());
            http.perform(post(URL).header("Authorization", "Bearer publisher-one").contentType("application/json")
                    .content(body.replace(":1}", ":1.0}"))).andExpect(status().isBadRequest());
            http.perform(post(URL).header("Authorization", "Bearer publisher-one").contentType("application/json")
                    .content(body)).andExpect(status().isCreated()).andExpect(jsonPath("$.state").value("AUTHORIZED"));
            http.perform(post(URL).header("Authorization", "Bearer publisher-one").contentType("application/json")
                    .content(body)).andExpect(status().isOk());
            var verified = http.perform(get(URL + "/" + FIRST).header("Authorization", "Bearer ingress-one"))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.successor.sessionGeneration").value(2))
                    .andExpect(jsonPath("$.issuedAt").value(fixture().at("/authorization/issuedAt").asText()))
                    .andExpect(jsonPath("$.expiresAt").value(fixture().at("/authorization/expiresAt").asText()))
                    .andReturn().getResponse().getContentAsByteArray();
            var live = RolloverStore.JSON.readTree(verified);
            String claim = RolloverStore.JSON.writeValueAsString(Map.of("authorizationId", live.get("authorizationId")));
            String confirm = RolloverStore.JSON.writeValueAsString(Map.of(
                    "authorizationId", live.get("authorizationId"), "successor", live.get("successor")));
            http.perform(post(URL + "/" + FIRST + "/confirm").header("Authorization", "Bearer ingress-one")
                    .contentType("application/json").content(confirm)).andExpect(status().isConflict());
            http.perform(post(URL + "/" + FIRST + "/claim").header("Authorization", "Bearer publisher-one")
                    .contentType("application/json").content(claim)).andExpect(status().isForbidden());
            http.perform(post(URL + "/" + FIRST + "/claim").header("Authorization", "Bearer ingress-one")
                    .contentType("application/json").content(claim))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.state").value("CLAIMED"));
            http.perform(post(URL + "/" + FIRST + "/confirm").header("Authorization", "Bearer ingress-one")
                    .contentType("application/json").content(confirm))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.state").value("ACTIVATED"));
        }
    }
}
