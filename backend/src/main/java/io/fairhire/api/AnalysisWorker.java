package io.fairhire.api;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Duration;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.net.http.HttpClient;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

@Component
class AnalysisWorker {
    static final String RULE_VERSION = "outcomes-v1";
    static final int MAX_ATTEMPTS = 3;
    private static final Logger LOG = LoggerFactory.getLogger(AnalysisWorker.class);

    record Claim(UUID applicationId, int attemptCount) {}
    record Input(UUID rubricVersionId, byte[] pdf, String sha256) {}
    record Request(String schemaVersion, UUID applicationId, UUID rubricVersionId, byte[] pdfBase64,
                   List<Jobs.Requirement> requirements) {}
    record Page(int pageNumber, String text, String status) {}
    record Assessment(UUID requirementId, String supportStatus, String explanation, Double retrievalScore,
                      String quote, Integer pageNumber, Integer startOffset, Integer endOffset) {}
    record Result(String schemaVersion, UUID applicationId, UUID rubricVersionId, String sha256, String parseStatus,
                  String modelVersion, String embeddingVersion, String promptVersion,
                  List<Page> pages, List<Assessment> assessments, String error, List<JsonNode> qwenAssessments) {}

    private final JdbcClient db;
    private final Jobs jobs;
    private final ApplicationService applications;
    private final TransactionTemplate transactions;
    private final RestClient analyzer;
    private final ObjectMapper json;

    AnalysisWorker(JdbcClient db, Jobs jobs, ApplicationService applications, TransactionTemplate transactions, ObjectMapper json,
                   @Value("${FAIR_HIRE_ANALYZER_URL:http://analyzer:8090}") String url) {
        this.db = db;
        this.jobs = jobs;
        this.applications = applications;
        this.transactions = transactions;
        this.json = json;
        var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
        var factory = new JdkClientHttpRequestFactory(client);
        factory.setReadTimeout(Duration.ofSeconds(220));
        this.analyzer = RestClient.builder().baseUrl(url).requestFactory(factory).build();
    }

    @Scheduled(fixedDelayString = "${FAIR_HIRE_ANALYSIS_POLL_MS:1000}")
    void process() {
        Claim claim = transactions.execute(status -> claim());
        if (claim == null) {
            return;
        }
        try {
            Input input = db.sql("""
                SELECT a.rubric_version_id, f.pdf, f.sha256
                  FROM applications a JOIN resume_files f ON f.application_id = a.id
                 WHERE a.id = :id
                """).param("id", claim.applicationId()).query(Input.class).single();
            var request = new Request("v1", claim.applicationId(), input.rubricVersionId(), input.pdf(),
                jobs.requirements(input.rubricVersionId()));
            byte[] payload = json.writeValueAsBytes(request);
            Result result = analyzer.post().uri("/v1/analyze").contentType(MediaType.APPLICATION_JSON)
                .contentLength(payload.length).body(payload).retrieve().body(Result.class);
            validate(request, input.sha256(), result);
            transactions.executeWithoutResult(status -> save(claim, result, request.requirements()));
        } catch (RestClientException error) {
            fail(claim, "Analyzer unavailable or request failed.");
        } catch (IllegalArgumentException | JsonProcessingException error) {
            fail(claim, "Analyzer returned an invalid response.");
        } catch (RuntimeException error) {
            LOG.warn("Could not process application {} ({})", claim.applicationId(), error.getClass().getSimpleName());
            fail(claim, "Analysis could not be stored.");
        }
    }

    private Claim claim() {
        var ready = db.sql("""
            SELECT application_id, attempt_count FROM processing_jobs
             WHERE (status = 'QUEUED' AND available_at <= now()) OR (status = 'RUNNING' AND lease_until < now())
             ORDER BY available_at, application_id FOR UPDATE SKIP LOCKED LIMIT 1
            """).query(Claim.class).optional().orElse(null);
        if (ready == null) {
            return null;
        }
        if (ready.attemptCount() > 0) {
            db.sql("""
                UPDATE processing_attempts SET finished_at = now(), error = 'Attempt expired.'
                 WHERE application_id = :id AND attempt = :attempt AND finished_at IS NULL
                """).param("id", ready.applicationId()).param("attempt", ready.attemptCount()).update();
        }
        if (ready.attemptCount() >= MAX_ATTEMPTS) {
            finishFailure(ready.applicationId(), "Analyzer attempt expired.");
            return null;
        }
        var claim = new Claim(ready.applicationId(), ready.attemptCount() + 1);
        db.sql("""
            UPDATE processing_jobs SET status = 'RUNNING', attempt_count = :attempt, lease_until = now() + interval '250 seconds'
             WHERE application_id = :id
            """).param("id", claim.applicationId()).param("attempt", claim.attemptCount()).update();
        db.sql("INSERT INTO processing_attempts (application_id, attempt) VALUES (:id, :attempt)")
            .param("id", claim.applicationId()).param("attempt", claim.attemptCount()).update();
        if (claim.attemptCount() == 1) {
            db.sql("UPDATE applications SET processing_status = 'ANALYZING' WHERE id = :id")
                .param("id", claim.applicationId()).update();
            applications.event(claim.applicationId(), "PROCESSING");
        }
        return claim;
    }

    static void validate(Request request, String sha256, Result result) {
        require(result != null && "v1".equals(result.schemaVersion())
            && request.applicationId().equals(result.applicationId())
            && request.rubricVersionId().equals(result.rubricVersionId())
            && sha256.equals(result.sha256()), "Mismatched analyzer response");
        require("TEXT_OK".equals(result.parseStatus()) || "UNREADABLE".equals(result.parseStatus()), "Invalid parse status");
        require(result.modelVersion() != null && result.embeddingVersion() != null && result.promptVersion() != null
            && result.pages() != null && result.assessments() != null, "Missing analyzer fields");

        Map<Integer, String> pages = new HashMap<>();
        for (Page page : result.pages()) {
            require(page != null && page.pageNumber() > 0 && page.text() != null
                && page.status() != null && Set.of("TEXT_OK", "EMPTY", "IMAGE_ONLY").contains(page.status())
                && pages.put(page.pageNumber(), page.text()) == null, "Invalid extraction page");
        }
        if ("TEXT_OK".equals(result.parseStatus())) {
            require(!result.pages().isEmpty() && result.pages().stream()
                .allMatch(page -> "TEXT_OK".equals(page.status()) && !page.text().isBlank()), "Invalid readable document");
        }
        Set<UUID> unmatched = new HashSet<>(request.requirements().stream().map(Jobs.Requirement::id).toList());
        for (Assessment assessment : result.assessments()) {
            require(assessment != null && unmatched.remove(assessment.requirementId()) && assessment.explanation() != null
                && assessment.supportStatus() != null && Set.of("SUPPORTED", "NOT_DEMONSTRATED", "UNCLEAR").contains(assessment.supportStatus())
                && (assessment.retrievalScore() == null || Double.isFinite(assessment.retrievalScore())), "Invalid assessment");
            if (assessment.quote() == null) {
                require(assessment.pageNumber() == null && assessment.startOffset() == null && assessment.endOffset() == null
                    && !"SUPPORTED".equals(assessment.supportStatus()), "Missing quote for evidence");
            } else {
                String page = assessment.pageNumber() == null ? null : pages.get(assessment.pageNumber());
                Integer start = assessment.startOffset();
                Integer end = assessment.endOffset();
                require(page != null && start != null && end != null && start >= 0 && end > start && end <= page.length()
                    && !assessment.quote().isBlank() && page.substring(start, end).equals(assessment.quote()), "Quote does not match extraction");
            }
        }
        require(unmatched.isEmpty(), "Missing requirement assessments");
    }

    private static void require(boolean value, String message) {
        if (!value) {
            throw new IllegalArgumentException(message);
        }
    }

    static String outcome(Result result, List<Jobs.Requirement> requirements) {
        if ("UNREADABLE".equals(result.parseStatus())) {
            return "REVIEW_PARSE";
        }
        if (result.error() != null) {
            return "REVIEW";
        }
        Set<UUID> mandatory = new HashSet<>(requirements.stream()
            .filter(r -> r.classification() == Jobs.Classification.MANDATORY).map(Jobs.Requirement::id).toList());
        if (!mandatory.isEmpty() && result.assessments().stream()
            .filter(a -> mandatory.contains(a.requirementId())).allMatch(a -> "SUPPORTED".equals(a.supportStatus()))) {
            return "ADVANCE";
        }
        return "REVIEW";
    }

    private boolean stillClaimed(Claim claim) {
        return db.sql("""
            SELECT application_id FROM processing_jobs
             WHERE application_id = :id AND status = 'RUNNING' AND attempt_count = :attempt FOR UPDATE
            """).param("id", claim.applicationId()).param("attempt", claim.attemptCount())
            .query(UUID.class).optional().isPresent();
    }

    private void save(Claim claim, Result result, List<Jobs.Requirement> requirements) {
        if (!stillClaimed(claim)) {
            return;
        }
        UUID run = UUID.randomUUID();
        for (var page : result.pages()) {
            db.sql("""
                INSERT INTO extracted_pages (application_id, page_number, page_text, parse_status)
                VALUES (:id, :page, :text, :status)
                """).param("id", claim.applicationId()).param("page", page.pageNumber())
                .param("text", page.text()).param("status", page.status()).update();
        }
        db.sql("""
            INSERT INTO assessment_runs
                (id, application_id, rubric_version_id, rule_version, model_version,
                 embedding_version, prompt_version, parse_status, analysis_error)
            VALUES (:run, :id, :rubric, :rule, :model, :embedding, :prompt, :parse, :error)
            """).param("run", run).param("id", claim.applicationId()).param("rubric", result.rubricVersionId())
            .param("rule", RULE_VERSION).param("model", result.modelVersion()).param("embedding", result.embeddingVersion())
            .param("prompt", result.promptVersion()).param("parse", result.parseStatus()).param("error", result.error()).update();
        for (var assessment : result.assessments()) {
            db.sql("""
                INSERT INTO requirement_assessments
                    (run_id, rubric_version_id, requirement_id, support_status, explanation,
                     retrieval_score, quote, page_number, start_offset, end_offset)
                VALUES (:run, :rubric, :requirement, :status, :explanation, :score, :quote, :page, :start, :end)
                """).param("run", run).param("rubric", result.rubricVersionId()).param("requirement", assessment.requirementId())
                .param("status", assessment.supportStatus()).param("explanation", assessment.explanation())
                .param("score", assessment.retrievalScore()).param("quote", assessment.quote())
                .param("page", assessment.pageNumber()).param("start", assessment.startOffset()).param("end", assessment.endOffset())
                .update();
        }
        if (result.qwenAssessments() != null) {
            for (var shadow : result.qwenAssessments()) {
                db.sql("""
                    INSERT INTO qwen_assessment_runs (run_id, requirement_id, payload)
                    VALUES (:run, :requirement, CAST(:payload AS jsonb))
                    """).param("run", run).param("requirement", UUID.fromString(shadow.path("requirementId").asText()))
                    .param("payload", shadow.toString()).update();
            }
        }
        db.sql("UPDATE applications SET processing_status = 'ANALYZED', proposed_outcome = :outcome WHERE id = :id")
            .param("outcome", outcome(result, requirements)).param("id", claim.applicationId()).update();
        db.sql("UPDATE processing_jobs SET status = 'DONE', error = NULL, lease_until = NULL WHERE application_id = :id")
            .param("id", claim.applicationId()).update();
        completeAttempt(claim, null);
        applications.event(claim.applicationId(), "NEEDS_REVIEW");
    }

    private void fail(Claim claim, String message) {
        transactions.executeWithoutResult(status -> {
            if (!stillClaimed(claim)) {
                return;
            }
            completeAttempt(claim, message);
            if (claim.attemptCount() >= MAX_ATTEMPTS) {
                finishFailure(claim.applicationId(), message);
            } else {
                db.sql("""
                    UPDATE processing_jobs
                       SET status = 'QUEUED', available_at = now() + interval '2 seconds', error = :error, lease_until = NULL
                     WHERE application_id = :id
                    """).param("id", claim.applicationId()).param("error", message).update();
            }
        });
    }

    private void completeAttempt(Claim claim, String message) {
        db.sql("""
            UPDATE processing_attempts SET finished_at = now(), error = :error
             WHERE application_id = :id AND attempt = :attempt
            """).param("id", claim.applicationId()).param("attempt", claim.attemptCount())
            .param("error", message).update();
    }

    private void finishFailure(UUID id, String message) {
        db.sql("UPDATE processing_jobs SET status = 'FAILED', error = :error, lease_until = NULL WHERE application_id = :id")
            .param("id", id).param("error", message).update();
        db.sql("UPDATE applications SET processing_status = 'ANALYSIS_FAILED', proposed_outcome = 'REVIEW' WHERE id = :id")
            .param("id", id).update();
        applications.event(id, "NEEDS_REVIEW");
    }
}
