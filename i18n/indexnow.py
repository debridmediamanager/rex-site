#!/usr/bin/env python3
"""Tell Bing and the other IndexNow search engines which pages changed. The same file in notes, zurg-site and rex-site.

  indexnow.py changed --site DIST --host HOST [--old DIR]   print the addresses whose text differs from the published
                                                            site (in DIR, or else fetched), new and removed ones too
  indexnow.py send --host HOST [--key KEY] < addresses      report them; run it once the new pages are live

"changed" goes before the deploy, "send" after it. A page counts as changed when its title, description or text does, so a
new template or menu does not report the whole site. Neither ever fails a publish: what goes wrong is a warning."""
import argparse, json, os, re, sys, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

KEY = "48332078b64b13f9fcae6073dd384e45"  # public by design: each host serves it at /<key>.txt to prove the reports are its own
API = "https://api.indexnow.org/indexnow"
UA = {"User-Agent": "Mozilla/5.0 (compatible; indexnow-publish)"}


def warn(text):
    print(f"::warning::IndexNow: {text}", file=sys.stderr)


class Text(HTMLParser):
    """Title, description and readable text. Menus are left out: a new entry is not a change to every page."""
    SKIP = ("script", "style", "nav", "header", "footer", "svg", "noscript")

    def __init__(self):
        super().__init__(); self.parts, self.depth = [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("name") == "description":
            self.parts.append(a.get("content") or "")
        self.depth += tag in self.SKIP

    def handle_endtag(self, tag):
        self.depth -= tag in self.SKIP and self.depth > 0

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


def text(page, markdown=None):
    p = Text(); p.feed(page.decode("utf-8", "replace") if markdown is None else page.decode("utf-8", "replace").split("</head>")[0])
    return " ".join(" ".join(p.parts).split()) + (markdown or b"").decode("utf-8", "replace")


def addresses(sitemap):
    return re.findall(r"<loc>\s*([^<\s]+)", sitemap.decode())


def folder(root):
    def read(path):
        for name in ([path + "index.html"] if path.endswith("/") else [path, path + ".html"]):
            full = os.path.join(root, name.lstrip("/"))
            if os.path.isfile(full):
                with open(full, "rb") as f:
                    return f.read()
        return None
    return read


def website(host):
    def read(path):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://{host}{path}", headers=UA), timeout=20) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None
            raise
    return read


def page(read, path):
    """What a reader gets there. Retype writes the page's own Markdown beside it, which holds the text and no menus."""
    body = read(path)
    if body is None:
        return None
    markdown = None
    if b'type="text/markdown"' in body:
        markdown = read(path + "index.md") or read(path.rstrip("/") + ".md")
    return text(body, markdown)


def changed(new, old, host):
    """Addresses of the pages that are new, different or gone. Both arguments read a path and give bytes or None."""
    listed = addresses(new("/sitemap.xml") or b"")
    before = old("/sitemap.xml")
    if not listed or before is None:
        warn("no sitemap to compare with, nothing is reported")
        return []
    mine = f"https://{host}/"
    listed, before = ([u for u in urls if u.startswith(mine)] for urls in (listed, addresses(before)))
    def differs(url):
        path = url[len(mine) - 1:]
        return page(new, path) != page(old, path)
    with ThreadPoolExecutor(8) as pool:
        flags = list(pool.map(differs, listed))
    return [u for u, yes in zip(listed, flags) if yes] + [u for u in before if u not in set(listed)]


def send(urls, host, key, opener=urllib.request.urlopen):
    if not urls:
        print("IndexNow: no page changed")
        return True
    body = json.dumps({"host": host, "key": key, "keyLocation": f"https://{host}/{key}.txt", "urlList": urls[:10000]}).encode()
    try:
        with opener(urllib.request.Request(API, body, {**UA, "Content-Type": "application/json; charset=utf-8"}), timeout=30) as r:
            print(f"IndexNow: {len(urls)} addresses reported, HTTP {r.status}")
            return True
    except Exception as e:  # Not tried again: the next edit of a page reports it once more.
        warn(f"{len(urls)} addresses were not reported: {e}")
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("changed", "send"))
    ap.add_argument("--host", required=True)
    ap.add_argument("--site"); ap.add_argument("--old"); ap.add_argument("--key", default=KEY)
    a = ap.parse_args()
    if a.mode == "send":
        send(sys.stdin.read().split(), a.host, a.key)
        return
    try:
        print("\n".join(changed(folder(a.site), folder(a.old) if a.old else website(a.host), a.host)))
    except Exception as e:
        warn(f"could not compare with the published site, nothing is reported: {e}")


if __name__ == "__main__":
    main()
