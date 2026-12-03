package io.fairhire.api;

import java.util.UUID;
import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

@Service
class DevelopmentIdentity {
    enum Role { STUDENT, RECRUITER }

    record User(UUID id, UUID organizationId, Role role) {}

    private final JdbcClient db;
    private final boolean enabled;

    DevelopmentIdentity(JdbcClient db, Environment environment) {
        this.db = db;
        this.enabled = environment.acceptsProfiles(Profiles.of("dev"));
    }

    User require(String header, Role requiredRole) {
        String email = switch (header == null ? "" : header) {
            case "student" -> "student@example.test";
            case "recruiter" -> "recruiter@example.test";
            default -> "";
        };
        if (!enabled || email.isEmpty()) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "Select a local development identity.");
        }
        User user = db.sql("SELECT id, organization_id, role FROM app_users WHERE email = :email")
            .param("email", email)
            .query((row, index) -> new User(
                row.getObject("id", UUID.class),
                row.getObject("organization_id", UUID.class),
                Role.valueOf(row.getString("role"))))
            .optional()
            .orElseThrow(() -> new ResponseStatusException(HttpStatus.UNAUTHORIZED, "Development identity unavailable."));
        if (user.role() != requiredRole) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "This action requires a different role.");
        }
        return user;
    }
}
