package io.fairhire.api;

import com.fasterxml.jackson.annotation.JsonUnwrapped;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.time.OffsetDateTime;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@Service
class Reviews {
    enum Decision { ADVANCE, REVIEW, REJECT }
    enum Support { SUPPORTED, NOT_DEMONSTRATED, UNCLEAR }
    enum Failure { MODEL_ASSESSMENT, RETRIEVAL, RUBRIC, CONFIRMED }
    record Correction(@NotNull UUID requirementId, @NotNull Support status, @NotBlank @Size(max = 400) String reason,
                      @Size(max = 4) List<@NotBlank @Size(max = 80) String> spanIds,
                      boolean trainingApproved, Failure failureType) {}
    record ReviewInput(@NotNull Decision outcome, @NotBlank @Size(max = 2000) String reason,
                       @Size(max = 2000) String publicFeedback,
                       @Size(max = 25) List<@NotNull @Valid Correction> corrections) {}
    record CorrectionTarget(UUID runId, String payload) {}
    record Assessment(UUID requirementId, String text, String classification, String supportStatus, String explanation,
                      Double retrievalScore, String quote, Integer pageNumber, Integer startOffset, Integer endOffset) {}
    record Run(String ruleVersion, String modelVersion, String embeddingVersion, String promptVersion, String parseStatus) {}
    record Review(UUID reviewerId, String action, String outcome, String reason, OffsetDateTime createdAt, String publicFeedback) {}
    record Notification(String recipient, String subject, String body) {}
    record Detail(@JsonUnwrapped ApplicationService.Summary summary, List<Assessment> assessments,
                  Run analysisRun, String analysisError, Review review, List<JsonNode> qwenAssessments,
                  List<JsonNode> corrections) {}

    private final JdbcClient db;
    private final ApplicationService applications;

    private final ObjectMapper json;

    Reviews(JdbcClient db, ApplicationService applications, ObjectMapper json) {
        this.db = db;
        this.applications = applications;
        this.json = json;
    }

    Detail detail(Accounts.Account recruiter, UUID id) {
        var summary = applications.recruiterSummary(recruiter, id, false);
        var assessments = db.sql("""
            SELECT a.requirement_id, q.requirement_text AS text, q.classification,
                   a.support_status, a.explanation, a.retrieval_score, a.quote, a.page_number, a.start_offset, a.end_offset
              FROM requirement_assessments a
              JOIN rubric_requirements q ON q.id = a.requirement_id
              JOIN assessment_runs r ON r.id = a.run_id
             WHERE r.application_id = :id ORDER BY q.position
            """).param("id", id).query(Assessment.class).list();
        var run = db.sql("""
            SELECT rule_version, model_version, embedding_version, prompt_version, parse_status
              FROM assessment_runs WHERE application_id = :id
            """).param("id", id).query(Run.class).optional().orElse(null);
        String error = db.sql("""
            SELECT COALESCE(r.analysis_error, p.error) AS error
              FROM processing_jobs p LEFT JOIN assessment_runs r ON r.application_id = p.application_id
             WHERE p.application_id = :id
            """).param("id", id).query((row, index) -> row.getString("error")).optional().orElse(null);
        var review = db.sql("""
            SELECT r.reviewer_id, r.action, r.outcome, r.reason, r.created_at, f.message AS public_feedback
              FROM recruiter_reviews r LEFT JOIN student_feedback f ON f.application_id = r.application_id
             WHERE r.application_id = :id
            """).param("id", id).query(Review.class).optional().orElse(null);
        var shadow = db.sql("""
            SELECT CAST(q.payload - 'messages' - 'rawResponse' AS text)
              FROM qwen_assessment_runs q JOIN assessment_runs r ON r.id = q.run_id
             WHERE r.application_id = :id ORDER BY q.requirement_id
            """).param("id", id).query((row, index) -> readJson(row.getString(1))).list();
        var corrections = db.sql("""
            SELECT CAST(jsonb_build_object('requirementId', requirement_id, 'status', status, 'reason', reason,
                        'spanIds', span_ids, 'trainingApproved', training_approved, 'failureType', failure_type) AS text)
              FROM requirement_review_feedback WHERE application_id = :id ORDER BY requirement_id
            """).param("id", id).query((row, index) -> readJson(row.getString(1))).list();
        return new Detail(summary, assessments, run, error, review, shadow, corrections);
    }

    @Transactional
    public Detail review(Accounts.Account recruiter, UUID id, ReviewInput input) {
        var current = applications.recruiterSummary(recruiter, id, true);
        if (current.proposedOutcome() == null || current.finalOutcome() != null) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "This application cannot be reviewed in its current state.");
        }
        String outcome = input.outcome().name();
        String action = outcome.equals(current.proposedOutcome()) ? "APPROVE" : "OVERRIDE";
        db.sql("""
            INSERT INTO recruiter_reviews (application_id, reviewer_id, action, outcome, reason)
            VALUES (:id, :reviewer, :action, :outcome, :reason)
            """).param("id", id).param("reviewer", recruiter.id()).param("action", action)
            .param("outcome", outcome).param("reason", input.reason().strip()).update();
        String feedback = input.publicFeedback() == null ? "" : input.publicFeedback().strip();
        if (!feedback.isEmpty()) {
            db.sql("INSERT INTO student_feedback (application_id, message) VALUES (:id, :message)")
                .param("id", id).param("message", feedback).update();
        }
        if (input.corrections() != null) {
            Set<UUID> seen = new HashSet<>();
            for (var correction : input.corrections()) {
                if (!seen.add(correction.requirementId())) {
                    throw invalidCorrection("Each requirement can be reviewed once.");
                }
                saveCorrection(id, correction);
            }
        }
        db.sql("UPDATE applications SET final_outcome = :outcome WHERE id = :id")
            .param("outcome", outcome).param("id", id).update();
        applications.event(id, "FINAL_DECISION");
        db.sql("""
            INSERT INTO notification_outbox (application_id, event_type, recipient, subject, body)
            VALUES (:id, 'FINAL_REVIEW', :recipient, 'Your Fair-Hire application update', :body)
            """).param("id", id).param("recipient", current.applicantEmail())
            .param("body", feedback.isEmpty() ? ApplicationService.candidateFeedback(outcome) : feedback).update();
        return detail(recruiter, id);
    }

    private void saveCorrection(UUID application, Correction correction) {
        var target = db.sql("""
            SELECT a.run_id, CAST(q.payload AS text) AS payload
              FROM requirement_assessments a JOIN assessment_runs r ON r.id = a.run_id
              LEFT JOIN qwen_assessment_runs q ON q.run_id = a.run_id AND q.requirement_id = a.requirement_id
             WHERE r.application_id = :application AND a.requirement_id = :requirement
            """).param("application", application).param("requirement", correction.requirementId())
            .query(CorrectionTarget.class).optional()
            .orElseThrow(() -> invalidCorrection("Requirement does not belong to this assessment."));
        var shadow = target.payload() == null ? json.getNodeFactory().nullNode() : readJson(target.payload());
        var spans = correction.spanIds() == null ? List.<String>of() : correction.spanIds();
        Set<String> available = new HashSet<>();
        shadow.path("passages").forEach(passage -> available.add(passage.path("id").asText()));
        if (!available.containsAll(spans) || new HashSet<>(spans).size() != spans.size()) {
            throw invalidCorrection("Select distinct citations from this requirement's evidence.");
        }
        Failure failure = correction.failureType() == null ? Failure.MODEL_ASSESSMENT : correction.failureType();
        var judgment = shadow.path("judgment");
        if (failure == Failure.CONFIRMED &&
                (!judgment.isObject() || !correction.status().name().equals(judgment.path("status").asText()))) {
            throw invalidCorrection("A confirmation must match an available Qwen assessment.");
        }
        if (correction.trainingApproved() &&
                (failure != Failure.MODEL_ASSESSMENT || !judgment.isObject() || available.isEmpty()
                    || (correction.status() != Support.UNCLEAR && spans.isEmpty()))) {
            throw invalidCorrection("Training eligibility requires a model correction with valid source evidence.");
        }
        db.sql("""
            INSERT INTO requirement_review_feedback
                (run_id, requirement_id, application_id, status, reason, span_ids, failure_type, training_approved)
            VALUES (:run, :requirement, :application, :status, :reason, CAST(:spans AS jsonb), :failure, :approved)
            """).param("run", target.runId()).param("requirement", correction.requirementId())
            .param("application", application).param("status", correction.status().name())
            .param("reason", correction.reason().strip()).param("spans", json.valueToTree(spans).toString())
            .param("failure", failure.name()).param("approved", correction.trainingApproved()).update();
    }

    private JsonNode readJson(String value) {
        try {
            return json.readTree(value);
        } catch (JsonProcessingException error) {
            throw new IllegalStateException("Invalid stored assessment JSON", error);
        }
    }

    private static ResponseStatusException invalidCorrection(String message) {
        return new ResponseStatusException(HttpStatus.BAD_REQUEST, message);
    }

    Notification preview(Accounts.Account recruiter, UUID id) {
        applications.recruiterSummary(recruiter, id, false);
        return db.sql("SELECT recipient, subject, body FROM notification_outbox WHERE application_id = :id")
            .param("id", id).query(Notification.class).optional()
            .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "Notification preview not found."));
    }
}

@RestController
@RequestMapping("/api/recruiter/applications")
class ReviewsController {
    private final Accounts accounts;
    private final Reviews reviews;

    ReviewsController(Accounts accounts, Reviews reviews) {
        this.accounts = accounts;
        this.reviews = reviews;
    }

    @GetMapping("/{id}")
    Reviews.Detail detail(Authentication auth, @PathVariable UUID id) {
        return reviews.detail(accounts.require(auth, "RECRUITER"), id);
    }

    @PostMapping("/{id}/review")
    Reviews.Detail review(Authentication auth, @PathVariable UUID id, @Valid @RequestBody Reviews.ReviewInput input) {
        return reviews.review(accounts.require(auth, "RECRUITER"), id, input);
    }

    @GetMapping("/{id}/notification-preview")
    Reviews.Notification preview(Authentication auth, @PathVariable UUID id) {
        return reviews.preview(accounts.require(auth, "RECRUITER"), id);
    }
}
