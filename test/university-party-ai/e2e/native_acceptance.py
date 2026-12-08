import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class App:
    def __init__(self, base):
        url = urllib.parse.urlsplit(base)
        if (url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port
                or url.username or url.password or url.query or url.fragment
                or url.path not in {"", "/"}):
            raise ValueError("Use the isolated WeKnora IPv4 loopback URL and port.")
        self.base = base.rstrip("/") + "/api/v1/"
        self.token = os.environ.get("WEKNORA_CONTENT_TOKEN", "")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def open(self, route, body=None, stream=False):
        headers = {}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if stream:
            headers["Accept"] = "text/event-stream"
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.base + route, payload, headers)
        try:
            return self.opener.open(request, timeout=100 if stream else 45)
        except urllib.error.HTTPError as error:
            try:
                reply = json.load(error)
                message = reply.get("message", reply.get("error", ""))
                if not isinstance(message, str):
                    message = ""
            except (ValueError, TypeError):
                message = ""
            raise RuntimeError(f"{route}: HTTP {error.code} {message}") from None

    def request(self, route, body=None):
        with self.open(route, body) as response:
            return json.load(response)

    def authorize(self, register=False):
        if self.token and not register:
            return
        credentials = {
            "email": os.environ.get("WEKNORA_TEST_EMAIL", ""),
            "password": os.environ.get("WEKNORA_TEST_PASSWORD", ""),
        }
        if not all(credentials.values()):
            raise ValueError("Set WEKNORA_TEST_EMAIL and WEKNORA_TEST_PASSWORD for the isolated account.")
        if register:
            self.request("auth/register", {**credentials, "username": "e2e-acceptance"})
        self.token = self.request("auth/login", credentials).get("token", "")
        if not self.token:
            raise RuntimeError("Native login did not provide a token.")


def native_model(app, kind, persist=True, unavailable=False):
    prefix = f"WEKNORA_{kind.upper()}_"
    name = os.environ[prefix + "MODEL"]
    base_url = os.environ[prefix + "BASE_URL"]
    api_key = os.environ.get(prefix + "API_KEY", "")
    if unavailable:
        base_url = "http://127.0.0.1:18199/v1"
    embedding = kind == "embedding"
    dimension = int(os.environ.get("WEKNORA_EMBEDDING_DIMENSION", "512"))
    test_payload = {
        "source": "remote", "provider": "openai",
        "modelName": name, "baseUrl": base_url, "apiKey": api_key,
    }
    route = "initialization/embedding/test" if embedding else "initialization/remote/check"
    if embedding:
        test_payload["dimension"] = dimension
    data = app.request(route, test_payload)["data"]
    if not persist:
        return data
    if data.get("available") is not True or embedding and data.get("dimension") != dimension:
        raise RuntimeError(f"{kind} model native connection test failed: {data.get('message', '')}")

    parameters = {"provider": "openai", "base_url": base_url, "api_key": api_key}
    if embedding:
        parameters["embedding_parameters"] = {"dimension": dimension, "truncate_prompt_tokens": 480}
    else:
        parameters["context_window"] = 8192
        parameters["max_output_tokens"] = 640
    stored = app.request("models", {
        "name": name, "type": "Embedding" if embedding else "KnowledgeQA",
        "source": "remote", "parameters": parameters,
    })["data"]
    return {"id": stored["id"], "name": name, "available": True,
            **({"dimension": dimension} if embedding else {})}


def run_questions(app, ledger, ids, keep):
    corpus = json.loads(Path(__file__).with_name("questions.json").read_text(encoding="utf-8"))
    scope_library = ledger["libraryIds"]
    docs = {item["id"]: item for item in ledger["sources"]}
    known_docs = {item["weknoraDocumentId"]: item["id"] for item in docs.values()
                  if item.get("weknoraDocumentId")}
    if ids - {question["id"] for question in corpus["questions"]}:
        raise ValueError("Unknown question ID.")

    for question in corpus["questions"]:
        if ids and question["id"] not in ids:
            continue
        scope = corpus["scopes"][question["scope"]]
        library = scope["library"]
        library_id = scope_library[library] if library else None
        session = app.request("sessions", {"title": f"Acceptance {question['id']}"})["data"]["id"]
        body = {
            "query": question["question"],
            "knowledge_base_ids": [library_id] if library_id else [],
            "web_search_enabled": False,
        }
        result = {
            "id": question["id"], "acceptance": question["acceptance"],
            "question": question["question"], "scope": scope,
            "expectation": question["expectation"], "expected": question["expected"],
            "expectedCitations": question["citations"], "sessionId": session,
        }
        try:
            with app.open(f"knowledge-chat/{session}", body, stream=True) as response:
                if response.headers.get_content_type() != "text/event-stream":
                    raise RuntimeError("The native API did not return an event stream.")
                events = [
                    json.loads(line[5:].strip()) for line in response if line.startswith(b"data:")
                    and line[5:].strip() not in {b"", b"[DONE]"}
                ]
            result["answer"] = "".join(event.get("content", "") for event in events
                                       if event.get("response_type") == "answer")
            result["errors"] = [event.get("content", "") for event in events
                                if event.get("response_type") == "error"]
            references = [item for event in events for item in event.get("knowledge_references", [])]
            result["references"] = [{**item, "sourceId": known_docs.get(item.get("knowledge_id"))}
                                    for item in references]
            result["completed"] = any(event.get("done") for event in events)
        except (OSError, RuntimeError, ValueError) as error:
            result.update(answer="", errors=[str(error)], references=[], completed=False)
        keep(result)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, help="Isolated WeKnora URL.")
    sub = parser.add_subparsers(dest="command", required=True)
    setup = sub.add_parser("setup")
    setup.add_argument("--register", action="store_true")
    setup.add_argument("--out", required=True, type=Path)
    faults = sub.add_parser("faults")
    faults.add_argument("--out", required=True, type=Path)
    questions = sub.add_parser("questions")
    questions.add_argument("--ledger", required=True, type=Path)
    questions.add_argument("--out", required=True, type=Path)
    questions.add_argument("--id", action="append", default=[])
    args = parser.parse_args()

    app = App(args.base)
    app.authorize(getattr(args, "register", False))
    if args.command == "setup":
        models = {kind: native_model(app, kind) for kind in ("chat", "embedding")}
        write_json(args.out, models)
        print("Both native model connections succeeded; model IDs saved.")
    elif args.command == "faults":
        results = {kind: native_model(app, kind, persist=False, unavailable=True)
                   for kind in ("chat", "embedding")}
        write_json(args.out, results)
        if any(data.get("available") is not False or not data.get("message") for data in results.values()):
            raise RuntimeError("One or more failure cases did not report a clear error.")
        print("Both native connection failures were reported.")
    else:
        ledger = json.loads(args.ledger.read_text(encoding="utf-8-sig"))
        results = []

        def keep(result):
            results.append(result)
            write_json(args.out, results)
            print(f"{result['id']}: completed={result['completed']}, "
                  f"errors={len(result['errors'])}, references={len(result['references'])}", flush=True)

        run_questions(app, ledger, set(args.id), keep)
        print("Review answers and cited source locations against the question corpus.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"Native acceptance runner: {error}", file=sys.stderr)
        sys.exit(1)
