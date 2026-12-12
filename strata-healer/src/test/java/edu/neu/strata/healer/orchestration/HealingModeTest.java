package edu.neu.strata.healer.orchestration;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;

class HealingModeTest {

    @Test
    void readsEachModeInAnyCase() {
        assertThat(HealingMode.fromProperty("full")).isEqualTo(HealingMode.FULL);
        assertThat(HealingMode.fromProperty("Rules-Only")).isEqualTo(HealingMode.RULES_ONLY);
        assertThat(HealingMode.fromProperty("rules_only")).isEqualTo(HealingMode.RULES_ONLY);
        assertThat(HealingMode.fromProperty(" OFF ")).isEqualTo(HealingMode.OFF);
    }

    @Test
    void emptyOrMissingMeansFull() {
        assertThat(HealingMode.fromProperty("")).isEqualTo(HealingMode.FULL);
        assertThat(HealingMode.fromProperty(null)).isEqualTo(HealingMode.FULL);
    }

    @Test
    void anUnknownModeStopsStartup() {
        assertThatThrownBy(() -> HealingMode.fromProperty("yolo"))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("full, rules-only or off");
    }
}
