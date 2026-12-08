"""Build offline reading copies and Markdown imports from pinned public originals."""
import hashlib
import html
import json
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
BLOCK = {"p", "li", "tr", "h1", "h2", "h3", "h4", "div", "br"}

class Paragraphs(HTMLParser):
    """Extract the article text, preserving displayed paragraph order."""

    def __init__(self, whole_fragment=False):
        super().__init__(convert_charrefs=True)
        self.whole_fragment = whole_fragment
        self.active = whole_fragment
        self.div_depth = 0
        self.parts = []
        self.paragraphs = []
        self.ignored = []

    def flush(self):
        paragraph = "".join(self.parts).strip()
        if paragraph:
            self.paragraphs.append(paragraph)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if not self.active:
            classes = dict(attrs).get("class", "").split()
            if tag == "div" and "v_news_content" in classes:
                self.active = True
                self.div_depth = 1
            return
        if tag in {"script", "style"}:
            self.ignored.append(tag)
        if self.ignored:
            return
        if tag == "div" and not self.whole_fragment:
            self.div_depth += 1
        if tag in BLOCK:
            self.flush()

    def handle_startendtag(self, tag, attrs):
        if tag in VOID:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not self.active:
            return
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
            return
        if tag in BLOCK:
            self.flush()
        if tag == "div" and not self.whole_fragment:
            self.div_depth -= 1
            if self.div_depth == 0:
                self.active = False

    def handle_data(self, data):
        if self.active and not self.ignored:
            self.parts.append(data)

def paragraphs(source_html):
    begin = "<!--repaste.body.begin-->"
    end = "<!--repaste.body.end-->"
    is_fragment = begin in source_html and end in source_html
    parser = Paragraphs(whole_fragment=is_fragment)
    if is_fragment:
        source_html = source_html.split(begin, 1)[1].split(end, 1)[0]
    parser.feed(source_html)
    parser.close()
    parser.flush()
    if len(parser.paragraphs) < 10:
        raise ValueError("Expected a full article with at least 10 paragraphs")
    return parser.paragraphs

def write(output, text):
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")

def offline_page(source, text):
    title = html.escape(source["title"])
    version = html.escape(source["version"])
    official = html.escape(source["url"], quote=True)
    issuer = html.escape(source["issuer"])
    original = html.escape(Path(source["originalPath"]).name, quote=True)
    article = "\n".join(f"<p>{html.escape(line)}</p>" for line in text)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{title}（{version}）</title>
<style>
body {{ margin: 2rem auto; max-width: 52rem; padding: 0 1.25rem; line-height: 1.8; font-family: system-ui, sans-serif; }}
h1 {{ line-height: 1.35; }}
article {{ margin-top: 2rem; }}
</style>
</head>
<body>
<h1>{title}</h1>
<p>{issuer} · {version} · {source["publishedAt"]}</p>
<p>本页保留原网页文章正文。附件及页面资源请从官网查阅。</p>
<p><a href="{official}">官方来源</a> · <a download href="../originals/{original}">保存的网页原件</a></p>
<article>
{article}
</article>
</body>
</html>
"""

def markdown_import(source, text):
    paragraphs_text = "\n\n".join(text)
    return f"""# {source["title"]}（{source["version"]}）

发布机关 {source["issuer"]}

发布日期 {source["publishedAt"]}

资料范围 {source["appliesTo"]}

来源 {source["url"]}

本机原件 {source["originalPath"]}

## 原文正文

{paragraphs_text}
"""

def main():
    catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
    for source in catalog["sources"]:
        original = ROOT / source["originalPath"]
        payload = original.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if digest != source["originalSha256"]:
            raise ValueError(f"Original hash changed: {source['id']}")
        if original.suffix == ".pdf":
            continue
        text = paragraphs(payload.decode("utf-8-sig"))
        write(ROOT / source["offlinePath"], offline_page(source, text))
        if source["importMethod"] == "markdown":
            write(ROOT / source["importPath"], markdown_import(source, text))
    print(f"Offline reading copies and Markdown derived from {len(catalog['sources'])} validated originals.")

if __name__ == "__main__":
    main()
