package edu.neu.strata.healer.diagnosis;

import java.util.List;

import edu.neu.strata.healer.model.ActionType;

/**
 * One rule from {@code rules.yaml}: when this alert fires (and, if {@code logContains} is set,
 * a recent log line contains one of those texts), propose this action with this confidence.
 */
public record Rule(String id, String alertName, List<String> logContains, ActionType action, double confidence) {

    public Rule {
        logContains = logContains == null ? List.of() : logContains;
    }
}
