"""Validate the delivered content package independently of the running instance."""
import hashlib
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[3] / "project" / "university-party-ai" / "content"
CATALOG = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
PAGES = json.loads((ROOT / "wiki-pages.json").read_text(encoding="utf-8"))
SOURCES = {item["id"]: item for item in CATALOG["sources"]}
PAGE_BY_SLUG = {page["slug"]: page for page in PAGES}

class ContentPackage(unittest.TestCase):
    def test_original_files_and_import_formats(self):
        self.assertEqual(len(SOURCES), len(CATALOG["sources"]))
        self.assertEqual({row["importMethod"] for row in SOURCES.values()} - {None},
                         {"url", "markdown", "pdf"})
        for source_id, source in SOURCES.items():
            with self.subTest(source_id=source_id):
                self.assertTrue(source["url"].startswith("https://"))
                for field in ("title", "version", "issuer", "publishedAt", "appliesTo", "validity"):
                    self.assertTrue(source[field])
                raw = (ROOT / source["originalPath"]).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), source["originalSha256"])
                if source["importMethod"] == "pdf":
                    self.assertTrue(raw.startswith(b"%PDF-"))
                    self.assertIn(b"%%EOF", raw[-1024:])
                elif source["importMethod"] == "markdown":
                    markdown = (ROOT / source["importPath"]).read_text(encoding="utf-8")
                    self.assertIn("## 原文正文", markdown)
                    self.assertIn(source["url"], markdown)

    def test_offline_body_has_no_remote_dependencies(self):
        for row in SOURCES.values():
            if not row["offlinePath"].endswith(".html"):
                continue
            with self.subTest(source_id=row["id"]):
                text = (ROOT / row["offlinePath"]).read_text(encoding="utf-8")
                self.assertIn(row["title"], text)
                self.assertIn("<article>", text)
                self.assertIn("default-src 'none'", text)
                self.assertNotRegex(text, r"<(?:script|iframe|object|img|video|link)\b")
                self.assertNotRegex(text, r"\b(?:src|srcset)\s*=")

    def test_wiki_graph_and_source_locations(self):
        self.assertEqual(len(PAGE_BY_SLUG), len(PAGES))
        self.assertTrue(20 <= len(PAGES) <= 30)
        for slug, page in PAGE_BY_SLUG.items():
            with self.subTest(slug=slug):
                body = (ROOT / page["path"]).read_text(encoding="utf-8")
                links = re.findall(r"\[\[([^|\]]+)\|([^\]]+)\]\]", body)
                self.assertTrue(links)
                for related_slug, title in links:
                    self.assertNotEqual(slug, related_slug)
                    self.assertEqual(PAGE_BY_SLUG[related_slug]["title"], title)
                for reference in page["sources"]:
                    source = SOURCES[reference["sourceId"]]
                    self.assertIn(slug, source["wikiPages"])
                    self.assertIn(reference["location"], body)
                    self.assertIn(source["offlinePath"], body)
                    self.assertIn(source["url"], body)

    def test_library_scopes_and_regulation_versions(self):
        self.assertEqual(SOURCES["dev-rules-2014"]["targetLibrary"], "历史资料")
        self.assertEqual(SOURCES["dev-rules-2014"]["validity"], "superseded")
        self.assertEqual(SOURCES["dev-rules-2026"]["supersedes"], "dev-rules-2014")
        self.assertEqual(SOURCES["dev-rules-2026"]["effectiveAt"], "2026-05-11")
        self.assertEqual(SOURCES["dev-rules-2026"]["webDate"], "2026-05-18")
        self.assertEqual(SOURCES["dev-rules-interpretation-2026"]["explains"], "dev-rules-2026")
        notices = [row for row in SOURCES.values() if row["type"] == "campus-notice"]
        self.assertEqual({row["school"] for row in notices}, {"西北大学", "陕西师范大学"})
        self.assertEqual(len({row["targetLibrary"] for row in notices}), len(notices))
        for row in notices:
            self.assertIn(row["graduationCohort"], {2025, 2026})
            self.assertEqual(row["targetLibrary"], f"{row['school']}{row['graduationCohort']}届")

    def test_high_risk_locations_and_notice_dates_survive_extraction(self):
        checks = {
            "dev-rules-2026": [
                r"第十三条[^<]+不少于五个工作日",
                r"第三十一条[^<]+预备期为一年",
                r"第三十三条[^<]+在三个月内审批",
                r"第四十四条[^<]+自发布之日起施行",
            ],
            "dev-rules-2014": [r"第三十二条[^<]+预备期为一年"],
            "nwu-2025": [r"7月4日", r"7月14日"],
            "nwu-2026": [r"7月10日", r"7月17日"],
            "snnu-2025": [r"6月20日前", r"纸质版介绍信"],
            "snnu-2026": [r"9月15日前", r"纸质介绍信管理功能"],
        }
        for source_id, patterns in checks.items():
            body = (ROOT / SOURCES[source_id]["offlinePath"]).read_text(encoding="utf-8")
            for pattern in patterns:
                with self.subTest(source_id=source_id, pattern=pattern):
                    self.assertRegex(body, pattern)

    def test_regulatory_source_graph_is_consistent(self):
        for row in SOURCES.values():
            for page_slug in row["wikiPages"]:
                self.assertIn(row["id"], {ref["sourceId"] for ref in PAGE_BY_SLUG[page_slug]["sources"]})
            self.assertEqual(row["deploymentStatus"], "not-imported")
            self.assertIsNone(row["weknoraDocumentId"])

if __name__ == "__main__":
    unittest.main()
