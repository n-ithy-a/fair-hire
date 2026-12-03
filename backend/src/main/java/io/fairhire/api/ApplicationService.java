package io.fairhire.api;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.pdmodel.PDDocument;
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

    private record JobRubric(UUID rubricVersionId) {}

    private final JdbcClient db;
    private final DevelopmentIdentity identities;

    ApplicationService(JdbcClient db, DevelopmentIdentity identities) {
        this.db = db;
        this.identities = identities;
    }

    @Transactional
    public Submission submit(String identity, UUID jobId, String name, String email, MultipartFile resume) {
        var student = identities.require(identity, DevelopmentIdentity.Role.STUDENT);
        JobRubric job = db.sql("""
            SELECT (SELECT r.id FROM rubric_versions r WHERE r.job_id = j.id
                     ORDER BY r.version DESC LIMIT 1) AS rubric_version_id
              FROM jobs j
             WHERE j.id = :job AND j.organization_id = :org
            """)
            .param("job", jobId)
            .param("org", student.organizationId())
            .query((row, index) -> new JobRubric(row.getObject("rubric_version_id", UUID.class)))
            .optional()
            .orElseThrow(() -> notFound("Job"));
        if (job.rubricVersionId() == null) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "This job has no rubric version.");
        }

        byte[] pdf = validatedPdf(resume);
        UUID id = UUID.randomUUID();
        db.sql("""
            INSERT INTO applications
                (id, job_id, organization_id, student_id, rubric_version_id, applicant_name, applicant_email)
            VALUES (:id, :job, :org, :student, :rubric, :name, :email)
            """)
            .param("id", id)
            .param("job", jobId)
            .param("org", student.organizationId())
            .param("student", student.id())
            .param("rubric", job.rubricVersionId())
            .param("name", name.strip())
            .param("email", email)
            .update();
        db.sql("""
            INSERT INTO resume_files (application_id, original_filename, content_type, pdf)
            VALUES (:id, :filename, 'application/pdf', :pdf)
            """)
            .param("id", id)
            .param("filename", safeFilename(resume.getOriginalFilename()))
            .param("pdf", pdf)
            .update();
        return new Submission(id, PENDING);
    }

    public Summary studentApplication(String identity, UUID id) {
        var student = identities.require(identity, DevelopmentIdentity.Role.STUDENT);
        return db.sql(SUMMARY_COLUMNS + """
             WHERE a.id = :id AND a.student_id = :student AND a.organization_id = :org
            """)
            .param("id", id)
            .param("student", student.id())
            .param("org", student.organizationId())
            .query(Summary.class)
            .optional()
            .orElseThrow(() -> notFound("Application"));
    }

    public ResumeDownload studentResume(String identity, UUID id) {
        var student = identities.require(identity, DevelopmentIdentity.Role.STUDENT);
        return db.sql("""
            SELECT f.original_filename, f.content_type, f.size_bytes, f.sha256, f.pdf
              FROM resume_files f
              JOIN applications a ON a.id = f.application_id
             WHERE a.id = :id AND a.student_id = :student AND a.organization_id = :org
            """)
            .param("id", id)
            .param("student", student.id())
            .param("org", student.organizationId())
            .query(ResumeDownload.class)
            .optional()
            .orElseThrow(() -> notFound("Résumé"));
    }

    @Transactional(readOnly = true)
    public List<Summary> recruiterApplications(String identity, UUID jobId, Outcome outcome) {
        var recruiter = identities.require(identity, DevelopmentIdentity.Role.RECRUITER);
        var query = db.sql(SUMMARY_COLUMNS + """
              JOIN jobs j ON j.id = a.job_id
             WHERE j.id = :job AND j.recruiter_id = :recruiter AND j.organization_id = :org
            """ + (outcome == null ? "" : " AND a.final_outcome = :outcome")
            + " ORDER BY a.submitted_at DESC, a.id DESC")
            .param("job", jobId)
            .param("recruiter", recruiter.id())
            .param("org", recruiter.organizationId());
        if (outcome != null) {
            query.param("outcome", outcome.name());
        }
        if (db.sql("SELECT id FROM jobs WHERE id = :job AND recruiter_id = :recruiter AND organization_id = :org")
            .param("job", jobId)
            .param("recruiter", recruiter.id())
            .param("org", recruiter.organizationId())
            .query(UUID.class)
            .optional()
            .isEmpty()) {
            throw notFound("Job");
        }
        return query.query(Summary.class).list();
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
