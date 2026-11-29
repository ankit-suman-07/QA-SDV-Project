package com.ankit.sdv.backend.rollover;

import org.springframework.boot.context.properties.ConfigurationProperties;

import java.nio.file.Path;
import java.time.Duration;
import java.util.HashSet;
import java.util.Map;

@ConfigurationProperties("sdv.v2.rollover")
record RolloverSettings(Path journal, Duration ttl, Map<String, String> publisherTokens,
                        Map<String, String> ingressTokens) {
    RolloverSettings {
        ttl = ttl == null ? Duration.ofSeconds(60) : ttl;
        if (journal == null || ttl.isNegative() || ttl.isZero()
                || ttl.compareTo(Duration.ofMinutes(10)) > 0
                || !valid(publisherTokens) || !valid(ingressTokens)) {
            throw new IllegalArgumentException("Invalid rollover settings");
        }
        var unique = new HashSet<>(publisherTokens.values());
        unique.addAll(ingressTokens.values());
        if (unique.size() != 2 * RolloverStore.VEHICLES.size()) {
            throw new IllegalArgumentException("Rollover credentials must be distinct");
        }
        publisherTokens = Map.copyOf(publisherTokens);
        ingressTokens = Map.copyOf(ingressTokens);
    }

    private static boolean valid(Map<String, String> tokens) {
        return tokens != null && tokens.keySet().equals(RolloverStore.VEHICLES)
                && tokens.values().stream().allMatch(t -> t != null && t.matches("[A-Za-z0-9._~+/=-]+"));
    }

    @Override public String toString() { return "RolloverSettings[credentials=REDACTED]"; }
}
