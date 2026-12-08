import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit


def check_corpus(path):
    corpus = json.loads(path.read_text(encoding="utf-8"))
    sources = corpus["sources"]
    scopes = corpus["scopes"]
    questions = corpus["questions"]
    errors = []

    if not 30 <= len(questions) <= 50:
        errors.append("Expected 30 to 50 questions.")
    if not all(urlsplit(source["url"]).scheme == "https"
               and urlsplit(source["url"]).netloc
               and source["version"] for source in sources.values()):
        errors.append("Every source needs an HTTPS URL and a declared version.")

    question_ids = Counter(question["id"] for question in questions)
    prompts = Counter(question["question"].strip() for question in questions)
    if any(count > 1 for count in question_ids.values()):
        errors.append("Question IDs must be unique.")
    if any(count > 1 for count in prompts.values()):
        errors.append("Question texts must be unique.")

    for question in questions:
        question_id = question["id"]
        if not re.fullmatch(r"Q\d{2}", question_id):
            errors.append(f"{question_id}: invalid question ID.")
        if question["scope"] not in scopes:
            errors.append(f"{question_id}: scope is missing.")
        if not question["question"].strip() or not question["expected"].strip():
            errors.append(f"{question_id}: question text or expected result is blank.")
        citations = question["citations"]
        if question["expectation"] not in {"answer", "unverified", "scope-needed-or-unverified"}:
            errors.append(f"{question_id}: invalid expectation.")
        if (question["expectation"] == "answer") != bool(citations):
            errors.append(f"{question_id}: expectation and citations disagree.")
        for citation in citations:
            source_id = citation["sourceId"]
            if source_id not in sources or not citation["locator"].strip():
                errors.append(f"{question_id}: unknown source or empty citation locator.")
            scope = scopes.get(question["scope"], {})
            school = scope.get("school")
            cohort = scope.get("cohort")
            school_prefix = {"西北大学": "nwu", "陕西师范大学": "snnu"}.get(school)
            if school_prefix and source_id != f"{school_prefix}-{cohort}":
                errors.append(f"{question_id}: source disagrees with school or cohort.")
            if question["scope"] == "central" and source_id == "dev-rules-2014":
                errors.append(f"{question_id}: historical source in current scope.")

    covered_scenarios = Counter(question["acceptance"] for question in questions)
    if set(covered_scenarios) != {"AC-02", "AC-03", "AC-04", "AC-05"}:
        errors.append("Question corpus must cover AC-02 through AC-05.")
    if len({(scope["school"], scope["cohort"]) for scope in scopes.values()
            if scope["library"] and scope["school"]}) < 4:
        errors.append("Corpus must cover two schools and two cohorts each.")

    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print(f"Questions: {len(questions)}, sources: {len(sources)}")
    print("Question coverage: " + ", ".join(
        f"{scenario}={count}" for scenario, count in sorted(covered_scenarios.items())
    ))
    print("Corpus structural check passed; acceptance scenarios require a live run.")
    return 0


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) == 2 else Path(__file__).with_name("questions.json")
    try:
        sys.exit(check_corpus(path))
    except (KeyError, TypeError, ValueError, OSError) as error:
        print(f"Invalid corpus: {error}", file=sys.stderr)
        sys.exit(1)
