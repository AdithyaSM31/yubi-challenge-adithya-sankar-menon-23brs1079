import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SUBMISSION = REPO / "SUBMISSION.md"
README = REPO / "README.md"

HEADER_FIELDS = ["Submission Header:", "Candidate Name:", "Institution & Roll Identifier:",
                 "GitHub Repository Link:", "Target Commit Hash:"]
SECTIONS = ["Problem Definition", "Solution Approach with usecase", "User Interface Design",
            "System Architecture & Technical Approach", "Invariants, Concurrency & Edge Conditions",
            "Empirical Benchmarks & Performance Metrics", "Trade-Off Analysis & Scalability Limits",
            "AI Assistance Audit Log"]
PLACEHOLDERS = re.compile(r"TODO|TBD|FIXME|XXX|\[(Full Name|URL|College Name|Problem Number)", re.IGNORECASE)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_submission_is_within_800_words():
    words = len(_text(SUBMISSION).split())        # strict: table pipes and bullets count too
    assert words <= 800, f"SUBMISSION.md has {words} words"


def test_submission_header_fields_are_filled():
    text = _text(SUBMISSION)
    for field in HEADER_FIELDS:
        line = next((ln for ln in text.splitlines() if field in ln), None)
        assert line is not None, f"missing header field {field!r}"
        value = line.split(field, 1)[1].strip(" *_`")
        assert value, f"{field} is empty"
    sha = re.search(r"Target Commit Hash:\**\s*`?([0-9a-f]+)`?", text)
    assert sha and 7 <= len(sha.group(1)) <= 40, "Target Commit Hash must be a 7-40 character hex SHA"
    assert "Problem 1" in text and "github.com/" in text


def test_submission_has_the_eight_sections_in_order():
    text = _text(SUBMISSION)
    positions = [text.find(s) for s in SECTIONS]
    assert all(p >= 0 for p in positions), [s for s, p in zip(SECTIONS, positions) if p < 0]
    assert positions == sorted(positions), "sections are out of template order"


def test_no_placeholders_left():
    for path in (SUBMISSION, README):
        hit = PLACEHOLDERS.search(_text(path))
        assert hit is None, f"{path.name}: placeholder {hit.group(0)!r}"


def test_readme_leads_with_the_one_command():
    text = _text(README)
    assert "docker compose up --build" in text
    assert text.find("docker compose up --build") < 800, "put the one command near the top"
    for out in ("results.csv", "rejections.csv", "report.json", "benchmark.json"):
        assert out in text, f"README should describe out/{out}"


@pytest.mark.parametrize("doc", [SUBMISSION, README], ids=lambda p: p.name)
def test_relative_links_resolve(doc):
    for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", _text(doc)):
        if "://" in target or target.startswith("mailto:"):
            continue
        assert (REPO / target).exists(), f"{doc.name} links to missing {target}"


def test_audit_log_has_a_real_ai_bug():
    text = _text(SUBMISSION)
    section = text[text.find("AI Assistance Audit Log"):]
    assert len(section.split()) >= 40, "section 8 needs at least one concrete bug, diagnosis and fix"
    assert (REPO / "docs" / "ai-audit-log.md").exists()
