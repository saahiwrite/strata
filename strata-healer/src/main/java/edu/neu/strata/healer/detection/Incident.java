package edu.neu.strata.healer.detection;

import java.time.Instant;

import edu.neu.strata.healer.model.Alert;

/**
 * An incident the healer is working on: its id, the alert that opened it and when.
 */
public record Incident(long id, Alert alert, Instant openedAt) {
}
