package edu.neu.strata.healer.orchestration;

import java.util.concurrent.Executor;
import java.util.concurrent.Executors;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import edu.neu.strata.healer.detection.Incident;
import edu.neu.strata.healer.model.Alert;
import edu.neu.strata.healer.model.Diagnosis;
import edu.neu.strata.healer.model.RiskAssessment;

/**
 * Keeps the order of the stages: diagnose, assess, then execute (or wait for a human). The
 * {@link HealingMode} can switch the LLM and the risk gate off, or healing altogether, for the benchmark.
 */
@Component
public class HealingOrchestrator {

    private static final Logger log = LoggerFactory.getLogger(HealingOrchestrator.class);

    private final IncidentLifecycle lifecycle;
    private final DiagnosisStage diagnosisStage;
    private final AssessmentStage assessmentStage;
    private final ExecutionStage executionStage;
    private final Executor background;
    private final HealingMode mode;

    @Autowired
    public HealingOrchestrator(IncidentLifecycle lifecycle, DiagnosisStage diagnosisStage,
                               AssessmentStage assessmentStage, ExecutionStage executionStage,
                               @Value("${strata.mode:full}") String mode) {
        this(lifecycle, diagnosisStage, assessmentStage, executionStage,
                Executors.newVirtualThreadPerTaskExecutor(), HealingMode.fromProperty(mode));
    }

    HealingOrchestrator(IncidentLifecycle lifecycle, DiagnosisStage diagnosisStage,
                        AssessmentStage assessmentStage, ExecutionStage executionStage, Executor background) {
        this(lifecycle, diagnosisStage, assessmentStage, executionStage, background, HealingMode.FULL);
    }

    HealingOrchestrator(IncidentLifecycle lifecycle, DiagnosisStage diagnosisStage,
                        AssessmentStage assessmentStage, ExecutionStage executionStage, Executor background,
                        HealingMode mode) {
        this.lifecycle = lifecycle;
        this.diagnosisStage = diagnosisStage;
        this.assessmentStage = assessmentStage;
        this.executionStage = executionStage;
        this.background = background;
        this.mode = mode;
        if (mode != HealingMode.FULL) {
            log.warn("Healing mode is {} (strata.mode); use full outside the benchmark", mode);
        }
    }

    public HealingMode mode() {
        return mode;
    }

    // Called by the webhook. Opens the incident and heals it in the background.
    public void handle(Alert alert) {
        lifecycle.openIfNew(alert).ifPresentOrElse(
                incident -> background.execute(() -> heal(incident)),
                () -> log.info("{} on {} is already being handled", alert.alertName(), alert.service()));
    }

    public void heal(Incident incident) {
        try {
            run(incident);
        } catch (RuntimeException e) {
            log.error("Healing incident {} failed", incident.id(), e);
            lifecycle.escalateIfOpen(incident, "unexpected error: " + e.getMessage());
        }
    }

    private void run(Incident incident) {
        lifecycle.begin(incident);
        if (mode == HealingMode.OFF) {
            lifecycle.escalate(incident, "healing is off (strata.mode=off), so a human fixes it");
            return;
        }

        boolean rulesOnly = mode == HealingMode.RULES_ONLY;
        DiagnosisStage.Result diagnosis = diagnosisStage.diagnose(incident, !rulesOnly);
        if (!diagnosis.found()) {
            lifecycle.escalate(incident, diagnosis.reason());
            return;
        }

        Diagnosis proposed = diagnosis.diagnosis().get();
        AssessmentStage.Result assessment = rulesOnly
                ? assessmentStage.assessWithoutRiskGate(incident, proposed)
                : assessmentStage.assess(incident, proposed);
        if (!assessment.allowed()) {
            lifecycle.reject(incident, proposed, assessment.rejectionReason());
            return;
        }

        RiskAssessment risk = assessment.risk();
        Decision decision = lifecycle.propose(incident, proposed, risk);
        switch (risk.level()) {
            case L2_APPROVAL -> lifecycle.awaitApproval(decision);
            case L3_HUMAN_ONLY -> lifecycle.handToHuman(incident, decision, "risk level needs a human");
            case L0_AUTO, L1_AUTO_UNDO -> executionStage.run(incident, proposed, decision);
        }
    }
}
