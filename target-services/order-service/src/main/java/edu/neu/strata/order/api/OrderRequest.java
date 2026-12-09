package edu.neu.strata.order.api;

/**
 * The body of {@code POST /orders}.
 *
 * @param sku      product code
 * @param quantity units to order
 */
public record OrderRequest(String sku, int quantity) {
}
