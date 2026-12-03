"""Cited shortlist and deterministic evidence rules validated in the replay."""

from dataclasses import dataclass
from math import isfinite
import re

from .models import configured_models, local_scores
from .retrieval import compare

@dataclass(frozen=True)
class Requirement:
    id: str
    text: str
    accepted: str
    technologies: tuple[str, ...] = ()


RUBRIC = (
    Requirement("internship", "Software engineering internship with a technical contribution",
                "An internship in software engineering and a specific personally performed technical contribution."),
    Requirement("fundamentals", "Programming fundamentals shown by an implementation or test",
                "Personal implementation or testing of an API, algorithm, data structure, SQL, concurrency, or equivalent programming technique."),
    Requirement("project", "Implemented backend, distributed systems, security, or AI product project",
                "An in-scope project, an individually owned implementation contribution, and a concrete technique, test, result or artifact."),
)
PARSER = Requirement("parser", "Personally implemented and tested a packet parser",
                     "The same owned parser implementation and a concrete test of its behavior.", ("C",))
HEADINGS = {"EXPERIENCE", "PROJECTS", "ACTIVITIES", "EDUCATION", "TECHNICAL SKILLS", "SKILLS"}
ALIASES = {
    "c": r"(?<![\w#+])c(?![\w#+]|\s*(?:\+\+|#))",
    "c++": r"(?<!\w)c\+\+(?:\s*(?:98|03|11|14|17|20|23|26))?(?![\w+])",
    "c#": r"(?<!\w)c#(?:\s*\d+(?:\.\d+)?)?(?![\w#])",
    "node.js": r"(?<!\w)node(?:\.js|js)(?!\w)",
    "go": r"(?<!\w)(?:Golang|Go)(?!\w)",
    "java": r"(?<!\w)java(?!\w)",
    "javascript": r"(?<!\w)javascript(?!\w)",
    ".net": r"(?<!\w)\.net(?!\w)",
    "ci/cd": r"(?<!\w)ci\s*/\s*cd(?!\w)",
}
DISQUALIFIER = re.compile(r"\b(?:guided|tutorial|copied|planned|plan to|shadowed)\b|\b(?:did not|didn['’]t|never)\s+(?:implement|build|write|own|test)\b|\b(?:team|teammate) (?:built|implemented|owned)\b", re.I)
ACTION = re.compile(
    r"(?:^|[.!;]\s+)(?:\s*[-•]\s*)?(?:I\s+)?"
    r"(?:implemented|built|wrote|owned|developed|designed|configured|decoded|added|tested|verified|mapped)\b",
    re.I,
)
TECHNICAL = re.compile(
    r"\b(?:apis?|endpoints?|migrations?|sql|indexes?|ingestion|unit tests?|token bucket|"
    r"workers?|idempotency|retrieval|parser|decoder|event consumers?|transaction rollback|"
    r"permission middleware|access control|token validation|audit logging|route permissions)\b",
    re.I,
)
VERIFICATION = re.compile(
    r"\b(?:tests?|tested|fuzz(?:ed|ing)?|validation checks?|verified|measured|covered|"
    r"replayed|load tests?|(?:fell|dropped|rose|increased|decreased) from\s+\d+\s+to\s+\d+)\b", re.I,
)
TECHNIQUE = re.compile(
    r"\b(?:idempotency keys?|deduplication keys?|unique database keys?|token bucket|"
    r"sql indexes?|transaction rollback|request validation|token validation|audit logging|"
    r"role mapping|route permissions|integration tests?|rate limit(?:er|ing)?)\b",
    re.I,
)


def mentions(text, tech):
    import unicodedata
    text = unicodedata.normalize("NFKC", text)
    tech = unicodedata.normalize("NFKC", tech).strip()
    key = tech.casefold()
    if key == "c":
        text = re.sub(r"\b(?:grade(?:\s+of)?|earned|received|scored)\s+(?:an?\s+)?C\b(?![+#])", "", text, flags=re.I)
    pattern = ALIASES.get(key, r"(?<!\w)" + r"\s+".join(map(re.escape, tech.split())) + r"(?!\w)")
    return bool(tech and re.search(pattern, text, 0 if key == "go" else re.I))


@dataclass(frozen=True)
class Span:
    id: str
    page: int
    start: int
    end: int
    section: str
    context: str
    quote: str


def spans(pages):
    result = []
    for page in pages:
        section = context = ""
        pending = None
        text = page["text"]
        for line in re.finditer(r"[^\n]+", text):
            value = line.group().strip()
            if not value:
                continue
            if value in HEADINGS or value.startswith("-") or not pending:
                if pending:
                    result.append(pending)
                pending = None
                if value in HEADINGS:
                    section, context = value, ""
                elif section in {"EXPERIENCE", "PROJECTS"}:
                    if not value.startswith("-"):
                        context = value
                    else:
                        pending = (line.start(), line.end(), section, context)
            elif pending:
                if re.search(r"\|\s*(?:\d{4}|[A-Z][a-z]{2}[-–])", value):
                    result.append(pending)
                    pending = None
                    context = value
                else:
                    pending = (pending[0], line.end(), pending[2], pending[3])
        if pending:
            result.append(pending)
        number = page["page_number"]
        for start, end, section, context in result:
            # Python offsets index original page text, including line breaks.
            yield Span(f"{number}:{start}:{end}", number, start, end, section, context, text[start:end])
        result.clear()


def ranked(req, items, signal):
    query = " ".join((req.text, req.accepted, *req.technologies))
    texts = [item.quote for item in items]
    if signal == "nomic":
        model = next(model for model in configured_models() if model.key == "nomic")
        return local_scores(model, query, texts)
    return [row["scores"]["bm25"] for row in compare(query, texts, lexical_only=True)["rows"]]


def shortlist(req, items, variant, dense=None, lexical=None):
    if not items:
        return []
    if lexical is None:
        lexical = ranked(req, items, "bm25")
    if variant == "bm25":
        dense = lexical
    elif dense is None:
        dense = ranked(req, items, "nomic")
    if len(dense) != len(items) or not all(map(isfinite, dense)):
        raise ValueError("Invalid retrieval scores")
    order = sorted(range(len(items)), key=lambda i: (-dense[i], i))
    if variant != "technology-slots" or not req.technologies:
        return [items[i] for i in order[:10]]
    chosen = order[:8]
    candidates = sorted(
        (i for i in order if i not in chosen and any(mentions(items[i].quote, t) for t in req.technologies)),
        key=lambda i: (-lexical[i], -dense[i], i),
    )
    chosen.extend(candidates[:2])
    chosen.extend(i for i in order if i not in chosen and len(chosen) < 10)
    return [items[i] for i in chosen]


def verdict(status, reason, ids=()):
    return {"status": status, "reason": reason, "spanIds": list(ids)}


def checklist(req, candidates):
    if req.id not in {item.id for item in (*RUBRIC, PARSER)}:
        return verdict("UNCLEAR", "No deterministic checklist exists for this requirement.")
    if not candidates:
        return verdict("UNCLEAR", "No citable candidate was retrieved.")
    for item in candidates:
        quote = item.quote
        if not all(mentions(quote + " " + item.context, tech) for tech in req.technologies):
            continue
        if DISQUALIFIER.search(quote) or not ACTION.search(quote) or not TECHNICAL.search(quote):
            continue
        if req.id == "internship" and (item.section != "EXPERIENCE" or not re.search(r"\bintern\b", item.context, re.I)):
            continue
        if req.id == "project" and item.section != "PROJECTS":
            continue
        if req.id == "parser" and not (
            re.search(r"\b(?:parser|decoder)\b", quote, re.I)
            and re.search(r"\b(?:tests?|tested|fuzz(?:ed|ing)?|verified)\b", quote, re.I)
        ):
            continue
        if VERIFICATION.search(quote):
            return verdict("SUPPORTED", "The cited work identifies a personal technical contribution with testing or verification.", [item.id])
        if TECHNIQUE.search(quote):
            return verdict("SUPPORTED", "The cited work identifies a personal contribution and a concrete implementation technique.", [item.id])
    if req.technologies and not any(all(mentions(item.quote + " " + item.context, t) for t in req.technologies) for item in candidates):
        return verdict("UNCLEAR", "The shortlist does not establish the required technology.")
    if req.id == "parser" and any(
        all(mentions(item.quote + " " + item.context, tech) for tech in req.technologies)
        and ACTION.search(item.quote) and not DISQUALIFIER.search(item.quote)
        for item in candidates
    ):
        return verdict("UNCLEAR", "The excerpts do not establish a test of the same owned parser.")
    return verdict("UNCLEAR", "The excerpts do not establish the required personal contribution, scope or verification.")


# The application's synthetic seed uses these rubric-v1 wordings.
SEED_EVIDENCE = "Concrete action and owned component backed by a technique, test, result, or inspectable artifact"
SEED_REQUIREMENTS = {
    "Prior software engineering internship with a described technical contribution": "internship",
    "Programming fundamentals demonstrated by an implementation or test": "fundamentals",
    "Implemented backend, distributed systems, security, or AI project with a specific owned contribution": "project",
}


def requirement_for(raw):
    text, accepted = raw["text"], raw["acceptedEvidence"]
    key = next((item.id for item in (*RUBRIC, PARSER)
                if (item.text, item.accepted) == (text, accepted)), "")
    if accepted == SEED_EVIDENCE:
        key = SEED_REQUIREMENTS.get(text, key)
    return Requirement(key, text, accepted, tuple(raw.get("requiredTechnologies", ())))


def assess_nomic(raw, candidates, pages, selected_passages=None):
    requirement = requirement_for(raw)
    dense = ranked(requirement, candidates, "nomic")
    selected = shortlist(requirement, candidates, "technology-slots", dense=dense)
    judgment = checklist(requirement, selected)
    cited = next((item for item in selected if item.id in judgment["spanIds"]), selected[0])
    original = pages[cited.page]
    if original[cited.start:cited.end] != cited.quote:
        raise ValueError("The selected citation does not match the extracted page.")
    if selected_passages is not None:
        if any(pages[item.page][item.start:item.end] != item.quote for item in selected):
            raise ValueError("The shortlist contains an invalid citation.")
        selected_passages.append((requirement, selected))
    start = len(original[:cited.start].encode("utf-16-le")) // 2
    end = start + len(cited.quote.encode("utf-16-le")) // 2
    return {
        "requirementId": raw["id"], "supportStatus": judgment["status"], "explanation": judgment["reason"],
        "retrievalScore": dense[candidates.index(cited)], "quote": cited.quote,
        "pageNumber": cited.page, "startOffset": start, "endOffset": end,
    }
