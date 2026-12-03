package io.fairhire.api;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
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
class Jobs {
    enum Classification { MANDATORY, PREFERRED }

    record DraftRequirement(@NotBlank @Size(max = 500) String text, @NotNull Classification classification,
                            @NotBlank @Size(max = 1000) String acceptedEvidence,
                            @Size(max = 10) List<@NotBlank @Size(max = 80) String> requiredTechnologies) {
        DraftRequirement {
            if (requiredTechnologies == null) {
                requiredTechnologies = List.of();
            }
        }
    }
    record Draft(@NotNull UUID organizationId, @NotBlank @Size(max = 140) String title,
                 @NotBlank @Size(max = 4000) String description,
                 @NotEmpty @Size(max = 25) List<@NotNull @Valid DraftRequirement> requirements) {}
    record Requirement(UUID id, String text, Classification classification, String acceptedEvidence,
                       List<String> requiredTechnologies) {
        Requirement(UUID id, String text, Classification classification, String acceptedEvidence) {
            this(id, text, classification, acceptedEvidence, List.of());
        }
    }
    private record RequirementRow(UUID id, String text, Classification classification, String acceptedEvidence,
                                  String requiredTechnologies) {}
    record Job(UUID id, UUID organizationId, String title, String description, boolean published,
               Integer rubricVersion, List<Requirement> requirements) {}
    record Rubric(UUID id, int version) {}
    private record JobRow(UUID id, UUID organizationId, String title, String description, boolean published,
                          String draftRequirements) {}

    private final JdbcClient db;
    private final ObjectMapper json;

    Jobs(JdbcClient db, ObjectMapper json) {
        this.db = db;
        this.json = json;
    }

    List<Job> publishedJobs() {
        return db.sql("""
            SELECT id, organization_id, published_title AS title, published_description AS description,
                   true AS published, '[]' AS draft_requirements
              FROM jobs WHERE published_title IS NOT NULL ORDER BY published_title, id
            """).query(JobRow.class).list().stream().map(row -> view(row, false)).toList();
    }

    Job publishedJob(UUID id) {
        var row = db.sql("""
            SELECT id, organization_id, published_title AS title, published_description AS description,
                   true AS published, '[]' AS draft_requirements
              FROM jobs WHERE id = :id AND published_title IS NOT NULL
            """).param("id", id).query(JobRow.class).optional().orElseThrow(Jobs::jobNotFound);
        return view(row, false);
    }

    List<Job> recruiterJobs(Accounts.Account recruiter, UUID org) {
        membership(recruiter, org);
        return db.sql("""
            SELECT id, organization_id, title, description, published_title IS NOT NULL AS published,
                   CAST(draft_requirements AS text) AS draft_requirements
              FROM jobs WHERE recruiter_id = :owner AND organization_id = :org ORDER BY title, id
            """).param("owner", recruiter.id()).param("org", org).query(JobRow.class).list()
            .stream().map(row -> view(row, true)).toList();
    }

    @Transactional
    public Job create(Accounts.Account recruiter, Draft draft) {
        membership(recruiter, draft.organizationId());
        UUID id = UUID.randomUUID();
        db.sql("""
            INSERT INTO jobs (id, organization_id, recruiter_id, title, description, draft_requirements)
            VALUES (:id, :org, :owner, :title, :description, CAST(:requirements AS jsonb))
            """).param("id", id).param("org", draft.organizationId()).param("owner", recruiter.id())
            .param("title", draft.title().strip()).param("description", draft.description().strip())
            .param("requirements", toJson(draft.requirements())).update();
        return view(owned(recruiter, id, false), true);
    }

    @Transactional
    public Job edit(Accounts.Account recruiter, UUID id, Draft draft) {
        var existing = owned(recruiter, id, true);
        if (!existing.organizationId().equals(draft.organizationId())) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "A job cannot move to another organization.");
        }
        db.sql("""
            UPDATE jobs SET title = :title, description = :description, draft_requirements = CAST(:requirements AS jsonb)
             WHERE id = :id
            """).param("title", draft.title().strip()).param("description", draft.description().strip())
            .param("requirements", toJson(draft.requirements())).param("id", id).update();
        return view(owned(recruiter, id, false), true);
    }

    @Transactional
    public Job publish(Accounts.Account recruiter, UUID id) {
        var job = owned(recruiter, id, true);
        var draft = draftRequirements(job);
        if (draft.stream().noneMatch(requirement -> requirement.classification() == Classification.MANDATORY)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Publish at least one mandatory requirement.");
        }
        int version = latestRubric(id) == null ? 1 : latestRubric(id).version() + 1;
        UUID rubricId = UUID.randomUUID();
        db.sql("""
            INSERT INTO rubric_versions (id, job_id, version, rubric)
            VALUES (:id, :job, :version, CAST(:rubric AS jsonb))
            """).param("id", rubricId).param("job", id).param("version", version)
            .param("rubric", job.draftRequirements()).update();
        int position = 0;
        for (var requirement : draft) {
            db.sql("""
                INSERT INTO rubric_requirements
                    (id, rubric_version_id, position, classification, requirement_text, accepted_evidence, required_technologies)
                VALUES (:id, :rubric, :position, :classification, :text, :evidence, CAST(:technologies AS jsonb))
                """).param("id", UUID.randomUUID()).param("rubric", rubricId)
                .param("position", ++position).param("classification", requirement.classification().name())
                .param("text", requirement.text().strip()).param("evidence", requirement.acceptedEvidence().strip())
                .param("technologies", toJson(requirement.requiredTechnologies().stream().map(String::strip).toList())).update();
        }
        db.sql("UPDATE jobs SET published_title = title, published_description = description WHERE id = :id")
            .param("id", id).update();
        return publishedJob(id);
    }

    private static ResponseStatusException jobNotFound() {
        return new ResponseStatusException(HttpStatus.NOT_FOUND, "Job not found.");
    }

    void requireOwnership(Accounts.Account recruiter, UUID id) {
        owned(recruiter, id, false);
    }

    private JobRow owned(Accounts.Account recruiter, UUID id, boolean lock) {
        return db.sql("""
            SELECT j.id, j.organization_id, j.title, j.description, j.published_title IS NOT NULL AS published,
                   CAST(j.draft_requirements AS text) AS draft_requirements
              FROM jobs j JOIN organization_memberships m ON m.organization_id = j.organization_id
             WHERE j.id = :id AND j.recruiter_id = :owner AND m.user_id = :owner
            """ + (lock ? " FOR UPDATE OF j" : ""))
            .param("id", id).param("owner", recruiter.id()).query(JobRow.class).optional()
            .orElseThrow(Jobs::jobNotFound);
    }

    private void membership(Accounts.Account recruiter, UUID org) {
        if (db.sql("SELECT user_id FROM organization_memberships WHERE user_id = :id AND organization_id = :org")
            .param("id", recruiter.id()).param("org", org).query(UUID.class).optional().isEmpty()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Organization not found.");
        }
    }

    Rubric latestRubric(UUID job) {
        return db.sql("SELECT id, version FROM rubric_versions WHERE job_id = :job ORDER BY version DESC LIMIT 1")
            .param("job", job).query(Rubric.class).optional().orElse(null);
    }

    List<Requirement> requirements(UUID rubric) {
        return db.sql("""
            SELECT id, requirement_text AS text, classification, accepted_evidence, CAST(required_technologies AS text) AS required_technologies
              FROM rubric_requirements WHERE rubric_version_id = :rubric ORDER BY position
            """).param("rubric", rubric).query(RequirementRow.class).list().stream().map(row -> new Requirement(row.id(), row.text(), row.classification(),
                row.acceptedEvidence(), fromJson(row.requiredTechnologies(), new TypeReference<List<String>>() {}))).toList();
    }

    private Job view(JobRow row, boolean draft) {
        var current = latestRubric(row.id());
        var requirements = draft
            ? draftRequirements(row).stream().map(r -> new Requirement(null, r.text(), r.classification(), r.acceptedEvidence(), r.requiredTechnologies())).toList()
            : requirements(current.id());
        return new Job(row.id(), row.organizationId(), row.title(), row.description(), row.published(),
            current == null ? null : current.version(), requirements);
    }

    private List<DraftRequirement> draftRequirements(JobRow row) {
        return fromJson(row.draftRequirements(), new TypeReference<List<DraftRequirement>>() {});
    }

    private <T> List<T> fromJson(String value, TypeReference<List<T>> type) {
        try {
            return json.readValue(value, type);
        } catch (JsonProcessingException error) {
            throw new IllegalStateException("Invalid stored draft rubric", error);
        }
    }

    private String toJson(Object value) {
        try {
            return json.writeValueAsString(value);
        } catch (JsonProcessingException error) {
            throw new IllegalArgumentException("Cannot serialize draft rubric", error);
        }
    }
}

@RestController
class JobsController {
    private final Accounts accounts;
    private final Jobs jobs;

    JobsController(Accounts accounts, Jobs jobs) {
        this.accounts = accounts;
        this.jobs = jobs;
    }

    @GetMapping("/api/jobs")
    List<Jobs.Job> published() {
        return jobs.publishedJobs();
    }

    @GetMapping("/api/jobs/{id}")
    Jobs.Job published(@PathVariable UUID id) {
        return jobs.publishedJob(id);
    }

    @GetMapping("/api/recruiter/jobs")
    List<Jobs.Job> jobs(Authentication auth, @RequestParam UUID organizationId) {
        return jobs.recruiterJobs(accounts.require(auth, "RECRUITER"), organizationId);
    }

    @PostMapping("/api/recruiter/jobs")
    @ResponseStatus(HttpStatus.CREATED)
    Jobs.Job create(Authentication auth, @Valid @RequestBody Jobs.Draft draft) {
        return jobs.create(accounts.require(auth, "RECRUITER"), draft);
    }

    @PutMapping("/api/recruiter/jobs/{id}")
    Jobs.Job edit(Authentication auth, @PathVariable UUID id, @Valid @RequestBody Jobs.Draft draft) {
        return jobs.edit(accounts.require(auth, "RECRUITER"), id, draft);
    }

    @PostMapping("/api/recruiter/jobs/{id}/publish")
    Jobs.Job publish(Authentication auth, @PathVariable UUID id) {
        return jobs.publish(accounts.require(auth, "RECRUITER"), id);
    }
}
