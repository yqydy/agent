"""Extract explicit applicability from headings and issuer lines, not incidental body dates."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

SCHOOL = re.compile(r"[\u4e00-\u9fff]{2,16}?(?:大学|学院|高等专科学校)")
COHORT = re.compile(r"((?:19|20)\d{2})\s*届")
EDITION = re.compile(r"((?:19|20)\d{2})\s*年?\s*(?:历史|修订|发布|印发|颁布|施行|试行)?版")
HISTORICAL = re.compile(r"历史版|历史资料|已废止|已失效|旧版")
ISSUER = re.compile(r"^(?:发布机关|发文单位|发布单位|适用学校|学校|资料范围|适用范围)[：:\s]+(.+)", re.M)


def extract(title: str, head: str, library: str = "") -> tuple[str, str, str, int]:
    lines = [line.strip("# \t") for line in head[:1200].splitlines() if line.strip()]
    labelled = ISSUER.findall("\n".join(lines))
    headings = [title, *lines[:2], library]
    school = ""
    for line in [*labelled, *headings]:
        match = SCHOOL.search(line)
        if match:
            name = re.sub(r"^(?:关于|来自|根据|转发|印发|适用于|中共)+", "", match.group())
            if len(name) >= 4 and name not in {"所在学院", "各学院", "二级学院"}:
                school = name
                break
    context = "\n".join([*headings, *labelled])
    cohort = COHORT.search(context)
    version = EDITION.search(context)
    return (school, cohort[1] if cohort else "", version[1] if version else "",
            int(bool(HISTORICAL.search(context))))


def refresh(conn, doc_id: str, head: str | None = None) -> None:
    row = conn.execute("""SELECT d.title,k.name FROM documents d JOIN knowledge_bases k ON k.id=d.kb_id
                          WHERE d.id=? AND d.source_type!='faq'""", (doc_id,)).fetchone()
    if row is None:
        return
    if head is None:
        head = "\n".join(r[0] for r in conn.execute(
            "SELECT content FROM chunks WHERE doc_id=? AND chunk_type='text' ORDER BY chunk_index LIMIT 3",
            (doc_id,)))
    conn.execute("""UPDATE documents SET scope_ready=1,school=?,cohort=?,edition=?,historical=? WHERE id=?""",
                 (*extract(row["title"], head, row["name"]), doc_id))


@dataclass(frozen=True)
class Scope:
    schools: tuple[str, ...]
    cohorts: tuple[str, ...]
    editions: tuple[str, ...]
    history: bool

    @property
    def explicit(self):
        return bool(self.schools or self.cohorts or self.editions)

    def sql(self):
        parts, args = [], []
        for column, values in (("school", self.schools), ("cohort", self.cohorts), ("edition", self.editions)):
            if values:
                parts.append(f"d.{column} IN ({','.join('?' for _ in values)})")
                args.extend(values)
        if not self.history and not self.editions:
            parts.append("d.historical=0")
        return " AND ".join(parts) or "1", args


def resolve(conn, query: str, kb_ids: list[str]) -> Scope:
    # Match the longest known names, so a school inside another school's name is not selected.
    names = conn.execute("""SELECT DISTINCT school FROM documents WHERE school!=''
                         AND kb_id IN (SELECT value FROM json_each(?)) ORDER BY length(school) DESC""",
                         (json.dumps(kb_ids),))
    schools = []
    remaining = query
    for row in names:
        if row[0] in remaining:
            schools.append(row[0])
            remaining = remaining.replace(row[0], " ")
    cohorts = tuple(dict.fromkeys(COHORT.findall(query)))
    if not schools:
        # Unknown schools must not inherit another school's annual notice.
        unknown = re.search(r"[\u4e00-\u9fff]{2,16}(?:大学|学院)(?=\s*(?:\d{4}届|的|毕业生))", query)
        if unknown:
            schools.append(unknown.group())
    return Scope(tuple(schools), cohorts, tuple(dict.fromkeys(EDITION.findall(query))),
                 bool(HISTORICAL.search(query)))


def preserve_query(original: str, rewritten: str) -> str:
    """A rewrite that dropped an explicit scope cannot be used as the only query."""
    for pattern in (COHORT, EDITION, SCHOOL):
        if any(match.group() not in rewritten for match in pattern.finditer(original)):
            return original
    return rewritten
