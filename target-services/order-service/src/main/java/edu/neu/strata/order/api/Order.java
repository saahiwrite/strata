package edu.neu.strata.order.api;

import java.time.Instant;

/**
 * An order as {@code /orders} returns it.
 *
 * @param id        order number, given by the service
 * @param sku       product code
 * @param quantity  units ordered
 * @param createdAt when the order was placed
 */
public record Order(long id, String sku, int quantity, Instant createdAt) {
}
