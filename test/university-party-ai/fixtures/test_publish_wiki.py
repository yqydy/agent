"""Verify publication preview, repeatability and conflict handling with test-only API responses."""
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3] / "project" / "university-party-ai" / "content"
CATALOG = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((ROOT / "wiki-pages.json").read_text(encoding="utf-8"))

class Api(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, status, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer fixture-token":
            return self.send_json(401, {})
        if self.path.startswith("/api/v1/knowledge-bases/"):
            library = self.server.libraries[self.path.rsplit("/", 1)[-1]]
            return self.send_json(200, {"data": library})
        if self.path.startswith("/api/v1/knowledge/"):
            doc = self.server.documents[self.path.rsplit("/", 1)[-1]]
            return self.send_json(200, {"data": doc})
        if "/wiki/pages/" in self.path:
            slug = self.path.split("/wiki/pages/", 1)[1]
            if slug in self.server.pages:
                return self.send_json(200, self.server.pages[slug])
            return self.send_json(404, {})
        self.send_json(500, {})

    def do_POST(self):
        if self.headers.get("Authorization") != "Bearer fixture-token":
            return self.send_json(401, {})
        if self.path.endswith("/wiki/pages"):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            slug = payload["slug"]
            if slug in self.server.pages:
                return self.send_json(409, {})
            self.server.pages[slug] = payload
            return self.send_json(201, payload)
        if self.path.endswith("/wiki/rebuild-links"):
            self.server.rebuilds += 1
            return self.send_json(200, {})
        self.send_json(500, {})


class PublishWikiContract(unittest.TestCase):
    def test_review_preview_rerun_and_conflict(self):
        wiki_id = str(uuid4())
        catalog = deepcopy(CATALOG)
        library_ids = {name: str(uuid4()) for name in catalog["libraries"]}
        with ThreadingHTTPServer(("127.0.0.1", 0), Api) as server, TemporaryDirectory() as workspace:
            server.rebuilds = 0
            server.pages = {}
            server.libraries = {key: {"name": name} for name, key in library_ids.items()}
            server.libraries[wiki_id] = {
                "name": catalog["wikiLibrary"],
                "wiki_config": {"auto_generate": False},
                "capabilities": {"wiki": True},
            }
            server.documents = {}
            for source in catalog["sources"]:
                if not source["targetLibrary"]:
                    continue
                document_id = str(uuid4())
                source["weknoraDocumentId"] = document_id
                server.documents[document_id] = {
                    "id": document_id,
                    "title": source["displayName"],
                    "knowledge_base_id": library_ids[source["targetLibrary"]],
                    "parse_status": "completed",
                }

            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            reviewed = Path(workspace) / "reviewed.json"

            def execute(*flags):
                args = [
                    "pwsh", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    str(ROOT / "Publish-Wiki.ps1"),
                    "-WikiLibraryId", wiki_id, "-BaseUrl", f"http://127.0.0.1:{server.server_port}",
                    "-ReviewedCatalogPath", str(reviewed), *flags,
                ]
                env = {**os.environ, "WEKNORA_CONTENT_TOKEN": "fixture-token", "NO_COLOR": "1"}
                return subprocess.run(args, env=env, text=True, encoding="utf-8", capture_output=True, timeout=35)

            try:
                reviewed.write_text(json.dumps(catalog), encoding="utf-8")
                result = execute()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Review is not complete", result.stderr)
                self.assertEqual(server.pages, {})

                for source in catalog["sources"]:
                    source["review"] = "approved"
                reviewed.write_text(json.dumps(catalog), encoding="utf-8")
                result = execute("-WhatIf")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(server.pages, {})
                self.assertEqual(server.rebuilds, 0)

                result = execute()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(set(server.pages), {item["slug"] for item in MANIFEST})
                self.assertTrue(all(page["status"] == "published" for page in server.pages.values()))
                self.assertEqual(len(server.pages["concept/pamphlet"]["source_refs"]), 0)
                self.assertEqual(len(server.pages["concept/regularization"]["source_refs"]), 1)
                self.assertEqual(server.rebuilds, 1)

                result = execute()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(server.pages), len(MANIFEST))
                self.assertEqual(server.rebuilds, 2)

                server.pages["concept/pamphlet"]["content"] = "edited by a maintainer"
                result = execute()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Existing page differs", result.stderr)
                self.assertEqual(server.rebuilds, 2)
                self.assertEqual(server.pages["concept/pamphlet"]["content"], "edited by a maintainer")
            finally:
                server.shutdown()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
