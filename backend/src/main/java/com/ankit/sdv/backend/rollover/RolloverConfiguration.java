package com.ankit.sdv.backend.rollover;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.io.IOException;
import java.time.Clock;

@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(name = "sdv.v2.rollover.enabled", havingValue = "true")
@EnableConfigurationProperties(RolloverSettings.class)
class RolloverConfiguration {
    @Bean
    RolloverStore rolloverStore(RolloverSettings settings, Clock clock) throws IOException {
        return new RolloverStore(settings.journal(), clock, settings.ttl());
    }
}
