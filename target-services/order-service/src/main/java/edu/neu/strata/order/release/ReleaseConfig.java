package edu.neu.strata.order.release;

import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * Registers {@link BrokenReleaseFilter} with the release settings from {@link ReleaseProperties},
 * so a {@code 1.1-broken} image fails requests (scenario S14) and a {@code 1.0} image does not.
 */
@Configuration
@EnableConfigurationProperties(ReleaseProperties.class)
public class ReleaseConfig {

    @Bean
    public BrokenReleaseFilter brokenReleaseFilter(ReleaseProperties release, MeterRegistry registry) {
        return new BrokenReleaseFilter(release, registry);
    }
}
