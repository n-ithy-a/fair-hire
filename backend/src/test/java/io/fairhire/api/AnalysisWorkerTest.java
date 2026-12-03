package io.fairhire.api;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class AnalysisWorkerTest {
    private static final String HASH = "synthetic-hash";
    private final UUID requirement = UUID.randomUUID();
    private final List<Jobs.Requirement> requirements =
        List.of(new Jobs.Requirement(requirement, "Build a parser", Jobs.Classification.MANDATORY, "Test corrupt frames."));
    private final AnalysisWorker.Request request =
        new AnalysisWorker.Request("v1", UUID.randomUUID(), UUID.randomUUID(), new byte[0], requirements);

    @Test
    void acceptsOnlyExactCitationsAndUtf16Offsets() {
        var result = result("TEXT_OK", null, "UNCLEAR", "Java", 3, 7);
        assertDoesNotThrow(() -> AnalysisWorker.validate(request, HASH, result));
        var fabricated = result("TEXT_OK", null, "SUPPORTED", "Rust", 3, 7);
        assertThrows(IllegalArgumentException.class, () -> AnalysisWorker.validate(request, HASH, fabricated));
        var wrongOffsets = result("TEXT_OK", null, "SUPPORTED", "Java", 2, 6);
        assertThrows(IllegalArgumentException.class, () -> AnalysisWorker.validate(request, HASH, wrongOffsets));
        assertThrows(IllegalArgumentException.class, () -> AnalysisWorker.validate(request, "other-hash", result));
    }

    @Test
    void deterministicRulesUseSupportInsteadOfScore() {
        assertEquals("REVIEW", AnalysisWorker.outcome(result("TEXT_OK", null, "UNCLEAR", "Java", 3, 7), requirements));
        assertEquals("ADVANCE", AnalysisWorker.outcome(result("TEXT_OK", null, "SUPPORTED", "Java", 3, 7), requirements));
        assertEquals("REVIEW", AnalysisWorker.outcome(result("TEXT_OK", "partial extraction", "SUPPORTED", "Java", 3, 7), requirements));
        assertEquals("REVIEW_PARSE", AnalysisWorker.outcome(result("UNREADABLE", null, "UNCLEAR", "Java", 3, 7), requirements));
    }

    private AnalysisWorker.Result result(String parse, String error, String support, String quote, int start, int end) {
        return new AnalysisWorker.Result("v1", request.applicationId(), request.rubricVersionId(), HASH, parse,
            "fixture-v1", "none", "none", List.of(new AnalysisWorker.Page(1, "🎸\nJava", "TEXT_OK")),
            List.of(new AnalysisWorker.Assessment(requirement, support, "Synthetic evidence", 99.0, quote, 1, start, end)), error, List.of());
    }
}
