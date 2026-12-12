package edu.neu.strata.healer.orchestration;

import java.util.Locale;

/**
 * How much of the healing pipeline runs, set with {@code strata.mode} ({@code STRATA_MODE}). The
 * benchmark (#46) compares the three to answer the research question; production uses {@link #FULL}.
 */
public enum HealingMode {

    /** Every stage: rules then the LLM, allow-list, risk score and L0-L3, execute, verify, trust. */
    FULL,

    /**
     * Rules only and no risk gate: the LLM is never asked, and an allow-listed action runs straight
     * away as if it were L0, with no approval. The allow-list still applies, because it is a hard
     * safety boundary rather than part of the risk gate. Verification, undo and trust still run.
     */
    RULES_ONLY,

    /** No healing: each incident is opened and handed to a human at once, like on-call without STRATA. */
    OFF;

    /** Reads {@code full}, {@code rules-only} or {@code off}, in any case. */
    public static HealingMode fromProperty(String value) {
        String normalised = value == null ? "" : value.trim().toLowerCase(Locale.ROOT);
        return switch (normalised) {
            case "", "full" -> FULL;
            case "rules-only", "rules_only" -> RULES_ONLY;
            case "off" -> OFF;
            default -> throw new IllegalArgumentException(
                    "strata.mode must be full, rules-only or off, was '" + value + "'");
        };
    }
}
