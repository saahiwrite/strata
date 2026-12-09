package edu.neu.strata.order;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Starts order-service, the main target service STRATA heals. The failure switches come from
 * {@code chaos-kit}; the broken release for scenario S14 is in {@code release/}.
 */
@SpringBootApplication
public class OrderServiceApplication {

    public static void main(String[] args) {
        SpringApplication.run(OrderServiceApplication.class, args);
    }
}
