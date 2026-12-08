"""Import the checked content package into an isolated WeKnora v0.9.1 instance."""
import argparse
import json
import mimetypes
import os
from pathlib import Path
import sys
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

CONTENT = Path(__file__).resolve().parents[3] / "project" / "university-party-ai" / "content"


class NativeApi:
    def __init__(self, base_url):
        url = urlsplit(base_url)
        if (url.scheme not in {"http", "https"} or url.hostname not in {"127.0.0.1", "::1", "localhost"}
                or url.username or url.path not in {"", "/"} or url.query or url.fragment):
            raise ValueError("Use the origin of the isolated loopback test instance.")
        self.url = base_url.rstrip("/") + "/api/v1"
        self.opener = build_opener(ProxyHandler({}))
        self.token = os.environ.get("WEKNORA_CONTENT_TOKEN")
        if not self.token:
            auth = {"email": os.environ["WEKNORA_TEST_EMAIL"], "password": os.environ["WEKNORA_TEST_PASSWORD"]}
            self.token = self.call("/auth/login", method="POST", body=auth)["token"]

    def call(self, route, method="GET", body=None, file=None):
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if file is not None:
            boundary = uuid4().hex
            media_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            prefix = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file.name}"\r\n'
                      f"Content-Type: {media_type}\r\n\r\n")
            data = prefix.encode("utf-8") + file.read_bytes() + f"\r\n--{boundary}--\r\n".encode("ascii")
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        request = Request(self.url + route, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=25) as response:
                return json.load(response)
        except HTTPError as error:
            payload = json.load(error)
            if error.code == 409 and payload.get("code", "").startswith("duplicate_") and payload.get("data"):
                return payload
            detail = payload.get("error") or payload.get("message")
            raise RuntimeError(f"{method} {route} returned HTTP {error.code}: {detail}") from None


def configure_libraries(api, catalog, args):
    existing = api.call("/knowledge-bases")["data"] or []
    found = {}
    for name in [*catalog["libraries"], catalog["wikiLibrary"]]:
        is_wiki = name == catalog["wikiLibrary"]
        matches = [entry for entry in existing if entry["name"] == name]
        if len(matches) > 1:
            raise RuntimeError(f"Library name is ambiguous: {name}")
        if matches:
            item = matches[0]
            if item["embedding_model_id"] != args.embedding_model_id or item["capabilities"]["wiki"] != is_wiki:
                raise RuntimeError(f"Existing library has a different model or Wiki setting: {name}")
        else:
            settings = {
                "name": name,
                "type": "document",
                "embedding_model_id": args.embedding_model_id,
                "summary_model_id": args.chat_model_id,
                "storage_provider_config": {"provider": "local"},
                "indexing_strategy": {
                    "vector_enabled": not is_wiki, "keyword_enabled": not is_wiki,
                    "wiki_enabled": is_wiki, "graph_enabled": False,
                },
                "wiki_config": {"auto_generate": False},
            }
            item = api.call("/knowledge-bases", method="POST", body=settings)["data"]
        found[name] = item["id"]
    return found


def import_sources(api, catalog, libraries):
    for source in catalog["sources"]:
        name = source["targetLibrary"]
        if not name:
            continue
        source["knowledgeBaseId"] = libraries[name]
        route = f"/knowledge-bases/{libraries[name]}/knowledge"
        try:
            if source["importMethod"] == "url":
                payload = {"url": source["url"], "title": source["displayName"]}
                response = api.call(route + "/url", method="POST", body=payload)
            else:
                response = api.call(route + "/file", method="POST", file=CONTENT / source["importPath"])
            source["weknoraDocumentId"] = response["data"]["id"]
            source["deploymentStatus"] = "submitted"
        except (RuntimeError, OSError, ValueError) as error:
            source["deploymentStatus"] = "import-error"
            source["testError"] = str(error)
            print(f"{source['id']}: {error}", file=sys.stderr)


def await_indexes(api, catalog, timeout):
    pending = [source for source in catalog["sources"] if source["deploymentStatus"] == "submitted"]
    finish = monotonic() + timeout
    while pending and monotonic() < finish:
        for source in pending.copy():
            route = f"/knowledge/{source['weknoraDocumentId']}"
            try:
                document = api.call(route)["data"]
                status = document["parse_status"]
                if status == "completed":
                    if document["title"] != source["displayName"]:
                        api.call(route, method="PUT", body={"title": source["displayName"]})
                    source["review"] = "approved"
                    source["deploymentStatus"] = status
                    pending.remove(source)
                    print(f"{source['id']}: completed", file=sys.stderr)
                elif status in {"failed", "cancelled"}:
                    source["deploymentStatus"] = status
                    source["testError"] = document.get("error_message")
                    pending.remove(source)
            except (RuntimeError, OSError, ValueError) as error:
                source["deploymentStatus"] = "verification-error"
                source["testError"] = str(error)
                pending.remove(source)
        if pending:
            sleep(2)
    for source in pending:
        source["deploymentStatus"] = "timeout"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--embedding-model-id", required=True)
    parser.add_argument("--chat-model-id", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--timeout", default=180, type=int)
    args = parser.parse_args()
    catalog = json.loads((CONTENT / "catalog.json").read_text(encoding="utf-8"))
    api = NativeApi(args.base)
    libraries = configure_libraries(api, catalog, args)
    catalog["libraryIds"] = libraries
    catalog["wikiLibraryId"] = libraries[catalog["wikiLibrary"]]
    import_sources(api, catalog, libraries)
    await_indexes(api, catalog, args.timeout)

    # The official interpretation stays outside retrieval in this isolated test.
    for source in catalog["sources"]:
        if not source["targetLibrary"]:
            source["review"] = "approved"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    missing = [source["id"] for source in catalog["sources"]
               if source["targetLibrary"] and source["deploymentStatus"] != "completed"]
    if missing:
        print("Not indexed: " + ", ".join(missing), file=sys.stderr)
    return bool(missing)


if __name__ == "__main__":
    sys.exit(main())
