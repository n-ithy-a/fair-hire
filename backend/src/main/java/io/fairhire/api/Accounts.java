package io.fairhire.api;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.context.HttpSessionSecurityContextRepository;
import org.springframework.security.web.csrf.CsrfToken;
import org.springframework.security.web.csrf.HttpSessionCsrfTokenRepository;
import org.springframework.stereotype.Service;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@Configuration
class BrowserSecurity {
    @Bean
    PasswordEncoder passwords() {
        return new BCryptPasswordEncoder();
    }

    @Bean
    HttpSessionSecurityContextRepository sessions() {
        return new HttpSessionSecurityContextRepository();
    }

    @Bean
    HttpSessionCsrfTokenRepository csrfTokens() {
        return new HttpSessionCsrfTokenRepository();
    }

    @Bean
    SecurityFilterChain apiSecurity(HttpSecurity http, HttpSessionSecurityContextRepository sessions,
                                    HttpSessionCsrfTokenRepository csrfTokens) throws Exception {
        return http
            .securityContext(config -> config.securityContextRepository(sessions))
            .requestCache(config -> config.disable())
            .csrf(config -> config.csrfTokenRepository(csrfTokens))
            .authorizeHttpRequests(config -> config
                .requestMatchers("/health", "/error", "/api/auth/csrf", "/api/auth/login", "/api/auth/signup").permitAll()
                .requestMatchers("/api/recruiter/**").hasRole("RECRUITER")
                .anyRequest().authenticated())
            .exceptionHandling(config -> config
                .authenticationEntryPoint((request, response, exception) -> response.sendError(401))
                .accessDeniedHandler((request, response, exception) -> response.sendError(403)))
            .logout(config -> config.logoutUrl("/api/auth/logout").deleteCookies("JSESSIONID")
                .logoutSuccessHandler((request, response, authentication) -> response.setStatus(204)))
            .build();
    }

    @Bean
    @Profile("dev")
    ApplicationRunner seedDevPasswords(JdbcClient db, PasswordEncoder passwords,
                                       @Value("${FAIR_HIRE_DEV_PASSWORD:}") String password) {
        return args -> {
            if (!password.isBlank()) {
                Accounts.validatePassword(password);
                db.sql("UPDATE app_users SET password_hash = :hash WHERE email IN ('student@example.test', 'recruiter@example.test', 'other-recruiter@example.test')")
                    .param("hash", passwords.encode(password)).update();
            }
        };
    }
}

@Service
class Accounts {
    record Organization(UUID id, String name) {}
    record Self(UUID id, String email, String role, List<Organization> organizations) {}
    record Account(UUID id, String email, String role, String passwordHash) {}

    private final JdbcClient db;
    private final PasswordEncoder passwords;
    private final String dummyHash;

    Accounts(JdbcClient db, PasswordEncoder passwords) {
        this.db = db;
        this.passwords = passwords;
        this.dummyHash = passwords.encode(UUID.randomUUID().toString());
    }

    Account signup(String email, String password) {
        validatePassword(password);
        String normalized = email.toLowerCase(Locale.ROOT);
        Account user = new Account(UUID.randomUUID(), normalized, "STUDENT", passwords.encode(password));
        try {
            db.sql("INSERT INTO app_users (id, email, role, password_hash) VALUES (:id, :email, 'STUDENT', :hash)")
                .param("id", user.id()).param("email", normalized).param("hash", user.passwordHash()).update();
        } catch (DuplicateKeyException error) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "Email already registered.");
        }
        return user;
    }

    static void validatePassword(String password) {
        if (password.length() < 12 || password.getBytes(StandardCharsets.UTF_8).length > 72) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Use at least 12 characters and at most 72 UTF-8 bytes.");
        }
    }

    Account authenticate(String email, String password) {
        var user = db.sql("SELECT id, email, role, password_hash FROM app_users WHERE lower(email) = :email")
            .param("email", email.toLowerCase(Locale.ROOT)).query(Account.class).optional();
        String hash = user.map(Account::passwordHash).orElse(dummyHash);
        if (password.getBytes(StandardCharsets.UTF_8).length > 72 || !passwords.matches(password, hash)
            || user.isEmpty() || user.get().passwordHash() == null) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "Invalid email or password.");
        }
        return user.get();
    }

    Self self(Authentication auth) {
        return self((Account) auth.getPrincipal());
    }

    Self self(Account account) {
        var orgs = db.sql("""
            SELECT o.id, o.name FROM organizations o
              JOIN organization_memberships m ON m.organization_id = o.id
             WHERE m.user_id = :user ORDER BY o.name
            """).param("user", account.id()).query(Organization.class).list();
        return new Self(account.id(), account.email(), account.role(), orgs);
    }

    Account require(Authentication auth, String role) {
        Account account = (Account) auth.getPrincipal();
        if (!account.role().equals(role)) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "This action requires a different role.");
        }
        return account;
    }
}

@RestController
@RequestMapping("/api/auth")
class AuthenticationController {
    record Credentials(@NotBlank @Email @Size(max = 254) String email,
                       @NotBlank @Size(max = 72) String password) {}

    private final Accounts accounts;
    private final HttpSessionSecurityContextRepository sessions;
    private final HttpSessionCsrfTokenRepository csrfTokens;

    AuthenticationController(Accounts accounts, HttpSessionSecurityContextRepository sessions,
                             HttpSessionCsrfTokenRepository csrfTokens) {
        this.accounts = accounts;
        this.sessions = sessions;
        this.csrfTokens = csrfTokens;
    }

    @GetMapping("/csrf")
    CsrfToken csrf(CsrfToken token) {
        return token;
    }

    @GetMapping("/me")
    Accounts.Self self(Authentication auth) {
        return accounts.self(auth);
    }

    @PostMapping("/signup")
    Accounts.Self signup(@Valid @RequestBody Credentials input, HttpServletRequest request, HttpServletResponse response) {
        return startSession(accounts.signup(input.email(), input.password()), request, response);
    }

    @PostMapping("/login")
    Accounts.Self login(@Valid @RequestBody Credentials input, HttpServletRequest request, HttpServletResponse response) {
        return startSession(accounts.authenticate(input.email(), input.password()), request, response);
    }

    private Accounts.Self startSession(Accounts.Account account, HttpServletRequest request, HttpServletResponse response) {
        request.getSession();
        request.changeSessionId();
        var context = SecurityContextHolder.createEmptyContext();
        var principal = new Accounts.Account(account.id(), account.email(), account.role(), null);
        context.setAuthentication(UsernamePasswordAuthenticationToken.authenticated(
            principal, null, List.of(new SimpleGrantedAuthority("ROLE_" + account.role()))));
        SecurityContextHolder.setContext(context);
        sessions.saveContext(context, request, response);
        csrfTokens.saveToken(null, request, response);
        return accounts.self(account);
    }
}
