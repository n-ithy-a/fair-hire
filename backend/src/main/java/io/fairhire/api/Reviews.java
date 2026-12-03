package io.fairhire.api;

import com.fasterxml.jackson.annotation.JsonUnwrapped;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.time.OffsetDateTime;
import java.util.List;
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
    record ReviewInput(@NotNull Decision outcome, @NotBlank @Size(max = 2000) String reason) {}
    record Assessment(UUID requirementId, String text, String classification, String supportStatus, String explanation,
                      Double retrievalScore, String quote, Integer pageNumber, Integer startOffset, Integer endOffset) {}
    record Run(String ruleVersion, String modelVersion, String embeddingVersion, String promptVersion, String parseStatus) {}
    record Review(UUID reviewerId, String action, String outcome, String reason, OffsetDateTime createdAt) {}
    record Notification(String recipient, String subject, String body) {}
    record Detail(@JsonUnwrapped ApplicationService.Summary summary, List<Assessment> assessments,
                  Run analysisRun, String analysisError, Review review) {}

    private final JdbcClient db;
    private final ApplicationService applications;

    Reviews(JdbcClient db, ApplicationService applications) {
        this.db = db;
        this.applications = applications;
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
            SELECT reviewer_id, action, outcome, reason, created_at FROM recruiter_reviews WHERE application_id = :id
            """).param("id", id).query(Review.class).optional().orElse(null);
        return new Detail(summary, assessments, run, error, review);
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
        db.sql("UPDATE applications SET final_outcome = :outcome WHERE id = :id")
            .param("outcome", outcome).param("id", id).update();
        applications.event(id, "FINAL_DECISION");
        db.sql("""
            INSERT INTO notification_outbox (application_id, event_type, recipient, subject, body)
            VALUES (:id, 'FINAL_REVIEW', :recipient, 'Your Fair-Hire application update', :body)
            """).param("id", id).param("recipient", current.applicantEmail())
            .param("body", ApplicationService.candidateFeedback(outcome)).update();
        return detail(recruiter, id);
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
