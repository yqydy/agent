import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        return None


def probe(kind, route, payload, result_checker):
    prefix = f"WEKNORA_{kind.upper()}_"
    base_url = os.environ.get(prefix + "BASE_URL", "").strip()
    model = os.environ.get(prefix + "MODEL", "").strip()
    api_key = os.environ.get(prefix + "API_KEY", "").strip()
    if not base_url or not model:
        print(f"{kind}: pending, set {prefix}BASE_URL and {prefix}MODEL.")
        return "pending"

    try:
        parsed = urllib.parse.urlsplit(base_url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("invalid Base URL")
        if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("HTTPS required for a non-loopback endpoint")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = "Bearer " + api_key
        endpoint = base_url.rstrip("/") + "/" + route
        request = urllib.request.Request(
            endpoint, data=json.dumps({"model": model, **payload}).encode("utf-8"), headers=headers
        )
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=25) as response:
            result = json.load(response)
        detail = result_checker(result)
    except urllib.error.HTTPError as error:
        print(f"{kind}: failed, HTTP {error.code}.")
        return "failed"
    except (urllib.error.URLError, TimeoutError):
        print(f"{kind}: failed, connection or network error.")
        return "failed"
    except (ValueError, KeyError, IndexError, TypeError):
        print(f"{kind}: failed, invalid configuration or response format.")
        return "failed"

    print(f"{kind}: response verified ({detail}).")
    return "passed"


def chat_result(result):
    text = result["choices"][0]["message"]["content"]
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty chat completion")
    return "non-empty chat completion"


def embedding_result(result):
    vector = result["data"][0]["embedding"]
    if not vector or any(type(number) not in {int, float} or not math.isfinite(number)
                         for number in vector):
        raise ValueError("invalid embedding vector")
    return f"embedding dimensions={len(vector)}"


if __name__ == "__main__":
    statuses = [
        probe("chat", "chat/completions",
              {"messages": [{"role": "user", "content": "Reply with OK."}]}, chat_result),
        probe("embedding", "embeddings", {"input": "WeKnora acceptance probe."}, embedding_result),
    ]
    if "failed" in statuses:
        sys.exit(1)
    if "pending" in statuses:
        sys.exit(2)
