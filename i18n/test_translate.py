#!/usr/bin/env python3
"""Offline checks for translate.py (no API calls): python3 i18n/test_translate.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import translate as T

# Code blocks never reach the model and come back exactly, indentation included.
md = "Run this:\n\n  ```bash\n  zurg setup\n  # not a heading\n  ```\n\nDone."
masked, blocks = T.protect_code(md)
assert "zurg setup" not in masked and "⟦C0⟧" in masked
assert T.restore_code(masked.replace("Run this", "Führe das aus"), blocks) == md.replace("Run this", "Führe das aus")

# A section the model keeps breaking is retried a paragraph at a time, never cut inside a code block.
sec = "\nOne `a`.\n\n```bash\nx\n\ny\n```\n\nTwo.\n"
assert T.paragraphs(sec) == ["\nOne `a`.\n\n", "```bash\nx\n\ny\n```\n\n", "Two.\n"] and "".join(T.paragraphs(sec)) == sec

# A link left as another page's English title takes that title's translation; image alt text is left alone.
tr = T.Translator("ja"); tr.key = None
tr.store("fm", "rex with your own app", "自分のアプリで rex を使う")
tr.store("md", "\nSee [rex with your own app](any-source.md) and ![rex with your own app](a.png).\n",
         "\n[rex with your own app](any-source.md) と ![rex with your own app](a.png) を参照。\n")
page = T.md_page(tr, "# T\n\nSee [rex with your own app](any-source.md) and ![rex with your own app](a.png).\n")
assert "[自分のアプリで rex を使う](any-source.md)" in page and "![rex with your own app](a.png)" in page, page

# Sections split at headings outside code only.
assert len(T.sections("## A\ntext\n```\n## not a heading\n```\n## B\nmore")) == 2

# A translation must keep code spans, link targets, tables and Retype markers; extra backticks are fine.
src = "Use `zurg setup` and [docs](../setup.md).\n\n| a | b |\n|---|---|\n\n+++ Linux"
assert T.check(src, "Nutze `zurg setup` und [Doku](../setup.md).\n\n| a | b |\n|---|---|\n\n+++ Linux") is None
assert T.check(src, "Nutze `zurg setup` auf `zen` und [Doku](../setup.md).\n\n| a | b |\n|---|---|\n\n+++ Linux") is None
assert "code spans" in T.check(src, "Nutze zurg setup und [Doku](../setup.md).\n\n| a | b |\n|---|---|\n\n+++ Linux")
assert "link targets" in T.check(src, "Nutze `zurg setup` und [Doku](../einrichtung.md).\n\n| a | b |\n|---|---|\n\n+++ Linux")
assert "table rows" in T.check(src, "Nutze `zurg setup` und [Doku](../setup.md).\n\n| a |\n|---|\n\n+++ Linux")
assert T.check(src, "") == "empty reply"
# A code span that wraps in the English may sit on one line in the translation (zurg's changelog).
wrapped = "zurg logged `cannot truncate data\\magic.journal ... Access is\ndenied.` every time it tidied `__magic__`."
assert T.check(wrapped, "zurg protokollierte `cannot truncate data\\magic.journal ... Access is denied.` jedes Mal bei `__magic__`.") is None
assert "code spans" in T.check(wrapped, "zurg protokollierte `cannot truncate data\\magic.journal` jedes Mal bei `__magic__`.")

# A reply in the wrong language is rejected, even with the right shape. Real cached replies: German on the
# Chinese and Japanese pages, Spanish on Indonesian ones, English left as it was, "I don't see any text",
# and single bad lines in good sections: German sentences, the model's own "Wait, that's not right".
# Right ones pass, including English names, bold UI labels and quoted error messages.
import json
cases = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "wrong_language.json"), encoding="utf-8"))
for c in cases:
    assert bool(T.check(c.get("src", c["text"]), c["text"], c["lang"])) == c["wrong"], (c["lang"], c["text"][:80])
# Japanese on a Chinese page and Spanish on an Indonesian one (real pairs with their English source above);
# an accented name the English already has is fine.
assert T.check("Play Pokémon", "Mainkan Pokémon sekarang", "id") is None
assert T.check("Watch in the Plex apps", "Ver en las apps de Plex", "id")  # a real zurg-site heading
assert T.check("Watch in the Plex apps", "Tonton di aplikasi Plex", "id") is None
# The model's own notes ("Wait, I should not wrap in a code fence"), its echo of our retry hint ("An earlier
# translation was rejected") and a code fence the English does not have are rejected, from the cache too.
assert "code fences" in T.check("Step one.\n\n⟦C0⟧\n\nDone.", "```\n第一步。\n```\n\n第一步。\n\n⟦C0⟧\n\n完成。", "zh")
assert T.check("How translations work", "Cara kerja terjemahan (translations)", "id") is None  # the English has it
note = next(c for c in cases if "Wait, I should not wrap" in c["text"])
tr = T.Translator(note["lang"]); tr.store("md", note["src"], note["text"])
assert tr.cached("md", note["src"]) is None
# Our retry hint came back translated as a last paragraph ("(Una traducción anterior fue rechazada: ...)") in 114
# cached sections of notes, in all nine languages. Real ones: rejected as new replies and as cache hits; the same
# sections without that paragraph pass.
fixtures = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
for c in json.load(open(os.path.join(fixtures, "retry_echo.json"), encoding="utf-8")):
    assert "retry hint" in (T.check(c["src"], c["text"], c["lang"]) or ""), (c["lang"], c["page"])
    assert T.check(c["src"], c["fixed"], c["lang"]) is None, (c["lang"], c["page"], T.check(c["src"], c["fixed"], c["lang"]))
    tr = T.Translator(c["lang"]); tr.store("md", c["src"], c["text"])
    assert tr.cached("md", c["src"]) is None
    tr.store("md", c["src"], c["fixed"])
    assert tr.cached("md", c["src"]) == c["fixed"]
assert T.check("An earlier translation was rejected by the reviewer.", "Eine frühere Übersetzung wurde abgelehnt, vom Prüfer.", "de") is None
# A reply that lost a paragraph or gained one: the sentence that opens a section ("No server needed for any of
# these.", "Stop rex for good:"), a closing ---, a line the model made up. Real cached replies from notes; code
# spans, links, tables and markers were all intact, so nothing caught them.
for c in json.load(open(os.path.join(fixtures, "lost_paragraphs.json"), encoding="utf-8")):
    assert T.check(c["src"], c["text"], c["lang"]) == "paragraphs differ", (c["lang"], c["page"], T.check(c["src"], c["text"], c["lang"]))
    tr = T.Translator(c["lang"]); tr.store("md", c["src"], c["text"])
    assert tr.cached("md", c["src"]) is None
assert T.blocks("One.\n\n```bash\na\n\nb\n```\n\n---\n") == 3  # a blank line inside a code block is not a break
assert T.check("Intro.\n\nMore `x`.\n\n---", "Einleitung.\n\nMehr `x`.\n\n---", "de") is None
# A bold run left open (real Russian reply: "**Movies** или **TV Shows», пока") is rejected.
assert T.check("Back to **Movies** or **TV Shows**, until", "в **Movies** или **TV Shows», пока", "ru") == "bold differ"
assert T.check("Back to **Movies** or **TV Shows**, until", "в **Movies** или **TV Shows**, пока", "ru") is None
# Short replies are told by script: zurg-site's Japanese page showed "Kostenlos" for "Free". Kept names pass.
assert T.check("Free for everyone", "Kostenlos für alle", "ja") and T.check("Free", "Kostenlos", "zh")
assert T.check("Plex Media Server", "Plex Media Server", "ja") is None and T.check("Free", "無料", "ja") is None
# and a wrong reply already in the cache counts as a miss, so the next run asks again
tr = T.Translator("ja")
tr.store("html", "Free", "Kostenlos"); tr.store("html", "Docs", "ドキュメント"); tr.store("md", cases[0]["text"], cases[0]["text"])
assert tr.cached("html", "Free") is None and tr.cached("html", "Docs") == "ドキュメント" and tr.cached("md", cases[0]["text"]) is None

# Translated headings keep Retype's English anchors (checked against a real build: 1,362 of 1,362).
seen = {}
assert [T.retype_slug(h, seen) for h in ["Use `zurg setup` now!", "A & B / C", "Dup", "Dup"]] == \
    ["use-zurg-setup-now", "a--b--c", "dup", "dup-1"]

# Links: pages move under /<lang>/, files stay put, other family sites point at the same language.
assert T.page_link("download.html", "index.html", "de") == "/de/download.html"
assert T.page_link("../", "jellyfin/index.html", "de") == "/de/"
assert T.page_link("tb.png", "jellyfin/index.html", "de") == "/jellyfin/tb.png"
assert T.page_link("/site.css?v=1", "index.html", "de") == "/site.css?v=1"
assert T.page_link("#access", "index.html", "de") == "#access"
assert T.family_link("https://notes.debridmediamanager.com/zurg/setup/#docker", "ja") == "https://notes.debridmediamanager.com/ja/zurg/setup/#docker"
assert T.family_link("https://zurg.debridmediamanager.com/install.sh", "ja") == "https://zurg.debridmediamanager.com/install.sh"
assert T.family_link("https://gatekeeper.debridmediamanager.com/", "ja") == "https://gatekeeper.debridmediamanager.com/"

# HTML pieces: text blocks with their inline markup, loose links beside blocks, nothing from code or scripts.
page = ('<div><p>Read <code>config.yml</code> first</p><a href="/x">Loose link</a></div>'
        '<pre>keep me</pre><script>var s = "no thanks";</script><img alt="A screenshot of it" src="a.png">')
seg = T.Segments(page)
assert [page[a:b] for a, b in seg.blocks] == ["Read <code>config.yml</code> first", "Loose link"]
assert [k for _, _, k in seg.attrs] == ["alt"]
# Links point at the URL Pages serves: /x.html answers with a 308 to /x.
assert T.served_href("/download.html#linux") == "/download#linux"
assert T.served_href("../jellyfin/index.html") == "../jellyfin/"
assert T.served_href("android.html") == "android"
assert T.served_href("https://zurg.debridmediamanager.com/download.html") == "https://zurg.debridmediamanager.com/download"
assert T.served_href("https://example.com/a.html") == "https://example.com/a.html"
assert T.served_href("/install.sh") == "/install.sh" and T.served_href("#top") == "#top"
out = T.html_page(None, '<html lang="en"><head></head><body><a href="/download.html">x</a></body></html>', "index.html", "h")
assert 'href="/download"' in out and 'href="/download.html"' not in out
nf = T.html_page(None, "<html><head></head><body></body></html>", "404.html", "h")
assert "hreflang" not in nf.split("</head>")[0] and 'href="/de/"' in nf and "/404" not in nf

tr = T.Translator("pt"); tr.key = None  # offline: no API calls, cached text only
pt = T.html_page(tr, '<html lang="en"><head><meta property="og:type" content="website"></head><body></body></html>', "index.html", "h")
assert '<meta property="og:locale" content="pt_BR">' in pt and 'lang="pt"' in pt

# JSON-LD follows the page into its language: the German Android page had breadcrumbs to the English one and an
# English description. The site's and the software's own names and addresses stay as they are.
tr = T.Translator("de"); tr.key = None
for k, v in {"Run it on your phone.": "Auf dem Handy ausführen.", "Android app": "Android-App",
             "Free for personal use.": "Privat kostenlos."}.items():
    tr.store("html", k, v); tr.mark_reviewed("html", k)
z = "https://zurg.debridmediamanager.com"
graph = [{"@type": "WebSite", "@id": z + "/#website", "name": "zurg", "url": z + "/"},
         {"@type": "MobileApplication", "name": "zurg+rex", "url": z + "/android", "description": "Run it on your phone.",
          "downloadUrl": z + "/android#install", "offers": {"@type": "Offer", "price": "0", "description": "Free for personal use."}},
         {"@type": "BreadcrumbList", "itemListElement": [{"position": 1, "name": "zurg", "item": z + "/"},
                                                         {"position": 2, "name": "Android app", "item": z + "/android"}]}]
de = T.html_page(tr, '<html lang="en"><head><script type="application/ld+json">\n' + json.dumps({"@graph": graph})
                 + "\n</script></head><body></body></html>", "android.html", "zurg.debridmediamanager.com")
site_, app, trail = json.loads(T.LD.search(de).group(2))["@graph"]
assert site_ == graph[0] and app["name"] == "zurg+rex" and app["description"] == "Auf dem Handy ausführen."
assert app["offers"]["description"] == "Privat kostenlos." and app["downloadUrl"] == z + "/de/android#install", app
assert [(c["name"], c["item"]) for c in trail["itemListElement"]] == [("zurg", z + "/de/"), ("Android-App", z + "/de/android")], trail

# seo(): every page names its translations, one sitemap lists all of them, served URLs only (no .html).
import tempfile
with tempfile.TemporaryDirectory() as site:
    def put(rel, text):
        os.makedirs(os.path.dirname(os.path.join(site, rel)) or site, exist_ok=True)
        open(os.path.join(site, rel), "w").write(text)
    page = "<html><head><title>x</title></head><body>x</body></html>"
    for rel in ("index.html", "download.html", "de/index.html", "de/download.html", "ja/index.html"):
        put(rel, page)
    put("old.html", '<html><head><meta http-equiv="refresh" content="0; url=/"></head></html>')
    T.seo(site, "example.org", ["de", "ja"])
    sm = open(os.path.join(site, "sitemap.xml")).read()
    assert sm.count("<loc>") == 5 and "download.html" not in sm and "old" not in sm
    assert '<loc>https://example.org/de/download</loc>' in sm
    head = open(os.path.join(site, "ja/index.html")).read()
    assert 'hreflang="de" href="https://example.org/de/"' in head and 'hreflang="x-default"' in head
    assert 'hreflang="ja"' not in open(os.path.join(site, "download.html")).read()  # no Japanese download page
    assert "Sitemap: https://example.org/sitemap.xml" in open(os.path.join(site, "robots.txt")).read()

# Sitemap dates come from git: the day the English source was last edited, on every language of the page. Moving a
# file is not an edit, and a shallow clone (what actions/checkout makes by default) gives no dates at all.
import subprocess
with tempfile.TemporaryDirectory() as tmp:
    repo, site = os.path.join(tmp, "repo"), os.path.join(tmp, "site")
    def git(*args, day="2026-01-01", cwd=repo):
        env = {**os.environ, "GIT_AUTHOR_DATE": day + "T12:00:00Z", "GIT_COMMITTER_DATE": day + "T12:00:00Z"}
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false",
                        "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, env=env, check=True, capture_output=True)
    def write(root, rel, text):
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        open(os.path.join(root, rel), "w").write(text)
    os.makedirs(repo); git("init", "-q")
    write(repo, "docs/index.md", "# Home\n"); write(repo, "docs/old.md", "# Guide\n\nOne.\n")
    git("add", "."); git("commit", "-qm", "a", day="2026-01-01")
    write(repo, "docs/old.md", "# Guide\n\nTwo.\n"); git("commit", "-qam", "b", day="2026-02-02")
    write(repo, "docs/page.md", "".join(f"Line {i} of a guide.\n" for i in range(30))); git("add", "."); git("commit", "-qm", "p", day="2026-01-05")
    os.makedirs(os.path.join(repo, "docs/zurg")); git("mv", "docs/old.md", "docs/zurg/new.md"); git("commit", "-qm", "c", day="2026-03-03")
    assert T.git_dates(os.path.join(repo, "docs")) == {"index.md": ("2026-01-01", "2026-01-01"), "zurg/new.md": ("2026-01-01", "2026-02-02"), "page.md": ("2026-01-05", "2026-01-05")}
    # notes cb57265 moved pages and left redirect stubs behind, which git reports as copies: they keep their first day
    # when the stub goes. A new page started from a copy of one that is still there has a first day of its own.
    guide = open(os.path.join(repo, "docs/page.md")).read()
    write(repo, "docs/zurg/page.md", guide + "Moved.\n"); write(repo, "docs/page.md", "---\nredirect: zurg/page.md\n---\n")
    git("add", "."); git("commit", "-qm", "d", day="2026-04-04"); git("rm", "-q", "docs/page.md"); git("commit", "-qm", "e", day="2026-05-05")
    write(repo, "docs/zurg/page.md", guide + "Moved again.\n"); write(repo, "docs/zurg/copy.md", guide + "Another page.\n")
    git("add", "."); git("commit", "-qm", "f", day="2026-06-06")
    dates = T.git_dates(os.path.join(repo, "docs"))
    assert dates["zurg/page.md"] == ("2026-01-05", "2026-06-06") and dates["zurg/copy.md"] == ("2026-06-06", "2026-06-06"), dates
    # Taking the page it was copied from away later does not change the copy's first day.
    write(repo, "docs/copy-of-index.md", guide + "Beside it.\n"); write(repo, "docs/zurg/copy.md", guide + "Another page!\n")
    git("add", "."); git("commit", "-qm", "f2", day="2026-06-06"); git("rm", "-q", "docs/zurg/copy.md"); git("commit", "-qm", "f3", day="2026-06-06")
    dates = T.git_dates(os.path.join(repo, "docs"))
    assert dates["copy-of-index.md"] == ("2026-06-06", "2026-06-06"), dates
    # An edit made only while merging counts, and days are UTC: 00:30 in Berlin is still the day before on a CI runner.
    git("checkout", "-qb", "side"); write(repo, "docs/index.md", "# Side\n"); git("commit", "-qam", "g", day="2026-06-07")
    git("checkout", "-q", "-"); write(repo, "docs/index.md", "# Main\n"); git("commit", "-qam", "h", day="2026-06-08")
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "merge", "-q", "side"], cwd=repo, capture_output=True)
    write(repo, "docs/index.md", "# Both\n"); git("add", ".")
    stamp = {"GIT_AUTHOR_DATE": "2026-07-08T00:30:00+02:00", "GIT_COMMITTER_DATE": "2026-07-08T00:30:00+02:00"}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                    "commit", "-qm", "merge"], cwd=repo, env={**os.environ, **stamp}, check=True)
    assert subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD^2"], cwd=repo, capture_output=True).returncode == 0
    assert T.git_dates(os.path.join(repo, "docs"))["index.md"] == ("2026-01-01", "2026-07-07")
    for rel in ("index.html", "zurg/new/index.html", "de/zurg/new/index.html", "generated/index.html"):
        write(site, rel, "<html><head></head><body>x</body></html>")
    T.seo(site, "example.org", ["de"], os.path.join(repo, "docs"))
    sm = open(os.path.join(site, "sitemap.xml")).read()
    assert "<loc>https://example.org/zurg/new/</loc>\n    <lastmod>2026-02-02</lastmod>" in sm, sm
    assert "<loc>https://example.org/de/zurg/new/</loc>\n    <lastmod>2026-02-02</lastmod>" in sm
    assert sm.count("<lastmod>") == 3  # a page with no source of its own has no date
    git("clone", "-q", "--depth", "1", "file://" + repo, os.path.join(tmp, "shallow"), cwd=tmp)
    assert T.git_dates(os.path.join(tmp, "shallow", "docs")) == {}

# Errors of meaning pass every structure check; the reviewer finds them. Real cached translations with the
# reviewer's real replies: "nicht schon abgelehnt" (de) said the opposite of "already rejected", ウォッチリスト
# (ja) was a watch list, not the wanted list, and 2750 万 (zh) was 27.5 million for 27.6 million.
errors = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "meaning_errors.json"), encoding="utf-8"))
for c in errors:
    tr = T.Translator(c["lang"]); tr.key, tr.reviewed, asked = "offline", {}, []
    tr.ask = lambda *a, **k: asked.append(k.get("model")) or c["reply"]
    tr.cache[tr.key_of("md", c["src"])] = c["text"]
    wrong = c["error"].split(":")[0]
    assert T.check(T.protect_code(c["src"])[0], T.protect_code(c["text"])[0], c["lang"]) is None  # the checks pass it
    out = T.translate_md_chunk(tr, c["src"])
    assert wrong not in out and out != c["text"], (c["lang"], c["error"])
    assert T.check(T.protect_code(c["src"])[0], T.protect_code(out)[0], c["lang"]) is None
    assert asked == [T.REVIEW_MODEL] and tr.is_reviewed("md", c["src"])
    assert T.translate_md_chunk(tr, c["src"]) == out and len(asked) == 1  # reviewed once, then cached
    tr.cache[tr.key_of("md", c["src"])] = c["text"]  # a new translation is reviewed again
    assert not tr.is_reviewed("md", c["src"])

# A fix is applied only when its text occurs exactly once and the result still passes the checks.
src = "Run `zurg setup` once.\n\nIt is already done."
ok = lambda t: not T.check(src, t, "de")
text = "Führe `zurg setup` einmal aus.\n\nEs ist nicht schon erledigt."
assert T.apply_fixes(text, [{"wrong": "nicht schon", "right": "schon"}], ok)[0] == text.replace("nicht schon", "schon")
assert T.apply_fixes(text, [{"wrong": "kein Text", "right": "x"}], ok)[0] == text  # not in the translation
assert T.apply_fixes(text, [{"wrong": "e", "right": "x"}], ok)[0] == text  # ambiguous
assert T.apply_fixes(text, [{"wrong": "`zurg setup`", "right": "zurg setup"}], ok)[0] == text  # breaks a code span
assert T.apply_fixes(text, [{"wrong": "erledigt.", "right": "erledigt.\n\nNoch ein Absatz."}], ok)[0] == text  # adds a paragraph

# Older translations are reviewed only within the run's budget.
tr = T.Translator("de"); tr.key, tr.reviewed, asked = "offline", {}, []
tr.ask = lambda *a, **k: asked.append(1) or '{"fixes": []}'
tr.cache[tr.key_of("md", src)] = text
T.SPENT.usd = T.REVIEW_BUDGET
assert T.translate_md_chunk(tr, src) == text and not asked and not tr.is_reviewed("md", src)
T.SPENT.usd = 0.0
assert T.translate_md_chunk(tr, src) == text and asked and tr.is_reviewed("md", src)

# Real Claude API replies (2026-12-07): a review is read and its cost counted from the tokens (791 in, 72 out at
# Opus 5.5's $4/$20), and a reply cut off at max_tokens fails only its piece. Needs the SDK: pip install anthropic.
import anthropic
from anthropic.types import Message
from anthropic.types.beta import BetaMessage
replies = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "claude_replies.json"), encoding="utf-8"))

class Stream:
    def __init__(self, message): self.message = message
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get_final_message(self): return self.message

class Fake:
    def __init__(self, review, translate):
        self.beta = type("B", (), {"messages": type("M", (), {"stream": lambda _, **k: Stream(review)})()})()
        self.messages = type("M", (), {"stream": lambda _, **k: Stream(translate)})()

tr = T.Translator("de"); tr.key = "offline"
tr.client = Fake(BetaMessage.model_validate(replies["review"]), Message.model_validate(replies["cut_off"]))
T.SPENT.usd = 0.0
fixes = json.loads(tr.ask("system", "user", model=T.REVIEW_MODEL))["fixes"]
assert fixes[0]["wrong"] == "Es ist nicht schon erledigt." and fixes[0]["right"] == "Es ist schon erledigt."
assert abs(T.SPENT.usd - (791 * 4 + 72 * 20) / 1e6) < 1e-9
assert tr.ask("system", "user") == "" and tr.api_error is None  # max_tokens: this piece only
assert T.cost("claude-haiku-5-5", Message.model_validate(replies["cut_off"]).usage) == (802 * 0.10 + 12 * 0.50) / 1e6

# A refused key or no credit stops translating at once (exit 4); it is not retried.
import httpx2  # the SDK's HTTP client since anthropic 1.0
def refuse(**k):
    raise anthropic.BadRequestError("Your credit balance is too low", response=httpx2.Response(
        400, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")), body=None)
tr = T.Translator("de"); tr.key = "offline"; tr.client = Fake(None, None)
tr.client.messages = type("M", (), {"stream": lambda _, **k: refuse(**k)})()
try:
    tr.ask("system", "user"); raise AssertionError("no error")
except RuntimeError:
    assert tr.api_error.startswith("Claude API 400") and tr.sent == 0

print("translate.py: all checks pass")
