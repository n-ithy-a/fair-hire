package io.fairhire.api;

import java.util.List;
import java.util.UUID;

/** Contract for a future adapter to the Python extractor. */
public interface ResumeAnalyzer {
    Analysis analyze(UUID applicationId, byte[] pdf);

    enum ParseStatus { TEXT_OK, UNREADABLE }

    record Page(int pageNumber, String text) {}

    record Analysis(ParseStatus parseStatus, List<Page> pages) {}
}
