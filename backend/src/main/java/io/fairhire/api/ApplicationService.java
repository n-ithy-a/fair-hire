package io.fairhire.api;

import com.fasterxml.jackson.annotation.JsonUnwrapped;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

@Service
class ApplicationService {
    private static final int MAX_PDF_BYTES = 2 * 1024 * 1024;
    private static final String PENDING = "PENDING_ANALYSIS";
    private static final String SUMMARY_COLUMNS = """
        SELECT a.id, a.job_id, a.applicant_name, a.applicant_email, a.rubric_version_id,
               r.version AS rubric_version, a.processing_status, a.proposed_outcome,
               a.final_outcome, a.submitted_at
          FROM applications a
          JOIN rubric_versions r ON r.id = a.rubric_version_id
        """;
    private static final byte[] PDF_HEADER = "%PDF-".getBytes(StandardCharsets.US_ASCII);

    enum Outcome { ADVANCE, REVIEW, REJECT, REVIEW_PARSE }

    record Submission(UUID id, String processingStatus) {}

    record Summary(UUID id, UUID jobId, String applicantName, String applicantEmail,
                   UUID rubricVersionId, int rubricVersion, String processingStatus,
                   String proposedOutcome, String finalOutcome, OffsetDateTime submittedAt) {}

    record ResumeDownload(String originalFilename, String contentType, int sizeBytes,
                          String sha256, byte[] pdf) {}

    record Event(String status, OffsetDateTime at) {}
    record StudentSummary(@JsonUnwrapped Summary summary, List<Event> timeline, String feedback) {}
    private record JobRubric(UUID rubricVersionId, UUID organizationId) {}

    private final JdbcClient db;
    private final Jobs jobs;

    ApplicationService(JdbcClient db, Jobs jobs) {
        this.db = db;
        this.jobs = jobs;
    }

    @Transactional
    public Submission submit(Accounts.Account student, UUID jobId, String name, String email, MultipartFile resume) {
        JobRubric job = db.sql("""
            SELECT (SELECT r.id FROM rubric_versions r WHERE r.job_id = j.id
                     ORDER BY r.version DESC LIMIT 1) AS rubric_version_id, j.organization_id
              FROM jobs j
             WHERE j.id = :job AND j.published_title IS NOT NULL
            """)
            .param("job", jobId)
            .query(JobRubric.class)
            .optional()
            .orElseThrow(() -> notFound("Job"));
        if (job.rubricVersionId() == null) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "This job has no rubric version.");
        }

        if (db.sql("SELECT id FROM applications WHERE student_id = :student AND job_id = :job LIMIT 1")
            .param("student", student.id()).param("job", jobId).query(UUID.class).optional().isPresent()) {
            throw duplicateApplication();
        }
        byte[] pdf = validatedPdf(resume);
        UUID id = UUID.randomUUID();
        try {
            db.sql("""
            INSERT INTO applications
                (id, job_id, organization_id, student_id, rubric_version_id, applicant_name, applicant_email)
            VALUES (:id, :job, :org, :student, :rubric, :name, :email)
            """)
            .param("id", id)
            .param("job", jobId)
            .param("org", job.organizationId())
            .param("student", student.id())
            .param("rubric", job.rubricVersionId())
            .param("name", name.strip())
            .param("email", email)
            .update();
        } catch (DuplicateKeyException error) {
            throw duplicateApplication();
        }
        db.sql("""
            INSERT INTO resume_files (application_id, original_filename, content_type, pdf)
            VALUES (:id, :filename, 'application/pdf', :pdf)
            """)
            .param("id", id)
            .param("filename", safeFilename(resume.getOriginalFilename()))
            .param("pdf", pdf)
            .update();
        db.sql("INSERT INTO processing_jobs (application_id) VALUES (:id)").param("id", id).update();
        event(id, "SUBMITTED");
        return new Submission(id, PENDING);
    }

    StudentSummary studentApplication(Accounts.Account student, UUID id) {
        return studentView(db.sql(SUMMARY_COLUMNS + " WHERE a.id = :id AND a.student_id = :student")
            .param("id", id).param("student", student.id()).query(Summary.class).optional()
            .orElseThrow(() -> notFound("Application")));
    }

    List<StudentSummary> studentApplications(Accounts.Account student) {
        return db.sql(SUMMARY_COLUMNS + " WHERE a.student_id = :student ORDER BY a.submitted_at DESC, a.id DESC")
            .param("student", student.id()).query(Summary.class).list().stream().map(this::studentView).toList();
    }

    private StudentSummary studentView(Summary summary) {
        var student = new Summary(summary.id(), summary.jobId(), summary.applicantName(), summary.applicantEmail(),
            summary.rubricVersionId(), summary.rubricVersion(), summary.processingStatus(),
            null, summary.finalOutcome(), summary.submittedAt());
        var events = db.sql("SELECT status, created_at AS at FROM application_events WHERE application_id = :id ORDER BY id")
            .param("id", summary.id()).query(Event.class).list();
        String feedback = null;
        if (summary.finalOutcome() != null) {
            feedback = db.sql("SELECT message FROM student_feedback WHERE application_id = :id")
                .param("id", summary.id()).query(String.class).optional()
                .orElseGet(() -> candidateFeedback(summary.finalOutcome()));
        }
        return new StudentSummary(student, events, feedback);
    }

    static String candidateFeedback(String outcome) {
        if (outcome == null) {
            return null;
        }
        return switch (outcome) {
            case "ADVANCE" -> "Your application will advance to the next stage.";
            case "REJECT" -> "Your application will not advance after recruiter review.";
            default -> "A recruiter reviewed your application. Additional review may be needed.";
        };
    }

    private static final String PDF_QUERY = """
        SELECT f.original_filename, f.content_type, f.size_bytes, f.sha256, f.pdf
          FROM resume_files f JOIN applications a ON a.id = f.application_id
        """;

    ResumeDownload studentResume(Accounts.Account student, UUID id) {
        return db.sql(PDF_QUERY + " WHERE a.id = :id AND a.student_id = :student")
            .param("id", id).param("student", student.id()).query(ResumeDownload.class)
            .optional().orElseThrow(() -> notFound("Résumé"));
    }

    private static final String RECRUITER_SCOPE = """
          JOIN jobs j ON j.id = a.job_id
          JOIN organization_memberships m ON m.organization_id = j.organization_id AND m.user_id = :recruiter
        """;
    private static final String RECRUITER_APPLICATION = " WHERE a.id = :id AND j.recruiter_id = :recruiter";

    ResumeDownload recruiterResume(Accounts.Account recruiter, UUID id) {
        return db.sql(PDF_QUERY + RECRUITER_SCOPE + RECRUITER_APPLICATION)
            .param("id", id).param("recruiter", recruiter.id()).query(ResumeDownload.class)
            .optional().orElseThrow(() -> notFound("Résumé"));
    }

    Summary recruiterSummary(Accounts.Account recruiter, UUID id, boolean lock) {
        return db.sql(SUMMARY_COLUMNS + RECRUITER_SCOPE + RECRUITER_APPLICATION + (lock ? " FOR UPDATE OF a" : ""))
            .param("id", id).param("recruiter", recruiter.id()).query(Summary.class)
            .optional().orElseThrow(() -> notFound("Application"));
    }

    List<Summary> recruiterApplications(Accounts.Account recruiter, UUID jobId, Outcome outcome) {
        jobs.requireOwnership(recruiter, jobId);
        var query = db.sql(SUMMARY_COLUMNS + RECRUITER_SCOPE + """
             WHERE j.id = :job AND j.recruiter_id = :recruiter
            """ + (outcome == null ? "" : " AND a.final_outcome = :outcome")
            + " ORDER BY a.submitted_at DESC, a.id DESC")
            .param("job", jobId).param("recruiter", recruiter.id());
        if (outcome != null) {
            query.param("outcome", outcome.name());
        }
        return query.query(Summary.class).list();
    }

    void event(UUID id, String status) {
        db.sql("INSERT INTO application_events (application_id, status) VALUES (:id, :status)")
            .param("id", id).param("status", status).update();
    }

    private static ResponseStatusException duplicateApplication() {
        return new ResponseStatusException(HttpStatus.CONFLICT, "You already applied to this job.");
    }

    private static String safeFilename(String original) {
        if (original == null) {
            return "resume.pdf";
        }
        String path = original.replace('\\', '/');
        String name = path.substring(path.lastIndexOf('/') + 1).replaceAll("[\\p{Cc}\\p{Cf}]", "").strip();
        if (name.isEmpty() || name.equals(".") || name.equals("..")) {
            return "resume.pdf";
        }
        if (name.codePointCount(0, name.length()) > 255) {
            return name.substring(0, name.offsetByCodePoints(0, 255));
        }
        return name;
    }

    private static byte[] validatedPdf(MultipartFile resume) {
        if (resume.getSize() > MAX_PDF_BYTES) {
            throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "The résumé exceeds 2 MiB.");
        }
        if (resume.isEmpty() || !"application/pdf".equalsIgnoreCase(resume.getContentType())) {
            throw invalidPdf();
        }
        final byte[] pdf;
        try {
            pdf = resume.getBytes();
        } catch (IOException error) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Could not read the uploaded résumé.", error);
        }
        if (pdf.length < PDF_HEADER.length
            || !java.util.Arrays.equals(pdf, 0, PDF_HEADER.length, PDF_HEADER, 0, PDF_HEADER.length)) {
            throw invalidPdf();
        }
        try (PDDocument document = Loader.loadPDF(pdf)) {
            if (document.isEncrypted() || document.getNumberOfPages() == 0) {
                throw invalidPdf();
            }
        } catch (IOException error) {
            throw invalidPdf();
        }
        return pdf;
    }

    private static ResponseStatusException invalidPdf() {
        return new ResponseStatusException(HttpStatus.BAD_REQUEST, "Upload a non-empty, valid, unencrypted PDF.");
    }

    private static ResponseStatusException notFound(String resource) {
        return new ResponseStatusException(HttpStatus.NOT_FOUND, resource + " not found.");
    }
}
