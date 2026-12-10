package edu.neu.strata.inventory;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * Starts inventory-service, the second target service STRATA heals. The failure switches come
 * from {@code chaos-kit}, which is auto-configured into this application.
 */
@SpringBootApplication
public class InventoryServiceApplication {

    public static void main(String[] args) {
        SpringApplication.run(InventoryServiceApplication.class, args);
    }
}
