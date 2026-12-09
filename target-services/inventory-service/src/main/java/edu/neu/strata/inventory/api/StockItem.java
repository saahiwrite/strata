package edu.neu.strata.inventory.api;

/**
 * One line of {@code GET /inventory}: a product and how many are in stock.
 *
 * @param sku       product code
 * @param available units in stock
 */
public record StockItem(String sku, int available) {
}
