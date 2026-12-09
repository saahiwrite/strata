package edu.neu.strata.healer.detection;

/**
 * Where an incident is: still open, healed, or handed to a human.
 */
public enum IncidentStatus {
    OPEN,
    RESOLVED,
    ESCALATED
}
