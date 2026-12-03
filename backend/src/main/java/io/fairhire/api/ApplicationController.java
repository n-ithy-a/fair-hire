package io.fairhire.api;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.http.CacheControl;
import org.springframework.http.ContentDisposition;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

@RestController
class ApplicationController {
    private static final String IDENTITY_HEADER = "X-Dev-User";

    record ApplicationForm(
        @NotBlank @Size(max = 120) String name,
        @NotBlank @Email @Size(max = 254) String email,
        @NotNull MultipartFile resume
    ) {}

    private final ApplicationService applications;
    private final JdbcClient db;

    ApplicationController(ApplicationService applications, JdbcClient db) {
        this.applications = applications;
        this.db = db;
    }

    @GetMapping("/health")
    Map<String, String> health() {
        db.sql("SELECT 1").query(Integer.class).single();
        return Map.of("status", "UP");
    }

    @PostMapping(path = "/api/jobs/{jobId}/applications", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    ResponseEntity<ApplicationService.Submission> submit(
        @RequestHeader(name = IDENTITY_HEADER, required = false) String identity,
        @PathVariable UUID jobId,
        @Valid @ModelAttribute ApplicationForm form
    ) {
        var submitted = applications.submit(identity, jobId, form.name(), form.email(), form.resume());
        return ResponseEntity.created(URI.create("/api/applications/" + submitted.id())).body(submitted);
    }

    @GetMapping("/api/applications/{id}")
    ApplicationService.Summary studentApplication(
        @RequestHeader(name = IDENTITY_HEADER, required = false) String identity,
        @PathVariable UUID id
    ) {
        return applications.studentApplication(identity, id);
    }

    @GetMapping(value = "/api/applications/{id}/resume", produces = MediaType.APPLICATION_PDF_VALUE)
    ResponseEntity<byte[]> studentResume(
        @RequestHeader(name = IDENTITY_HEADER, required = false) String identity,
        @PathVariable UUID id
    ) {
        var resume = applications.studentResume(identity, id);
        var disposition = ContentDisposition.attachment()
            .filename(resume.originalFilename(), StandardCharsets.UTF_8)
            .build();
        String digest = Base64.getEncoder().encodeToString(HexFormat.of().parseHex(resume.sha256()));
        return ResponseEntity.ok()
            .contentType(MediaType.parseMediaType(resume.contentType()))
            .contentLength(resume.sizeBytes())
            .cacheControl(CacheControl.noStore())
            .header(HttpHeaders.CONTENT_DISPOSITION, disposition.toString())
            .header("Content-Digest", "sha-256=:" + digest + ":")
            .header("X-Content-Type-Options", "nosniff")
            .body(resume.pdf());
    }

    @GetMapping("/api/recruiter/jobs/{jobId}/applications")
    List<ApplicationService.Summary> recruiterApplications(
        @RequestHeader(name = IDENTITY_HEADER, required = false) String identity,
        @PathVariable UUID jobId,
        @RequestParam(required = false) ApplicationService.Outcome outcome
    ) {
        return applications.recruiterApplications(identity, jobId, outcome);
    }
}
