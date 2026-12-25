"""indexnow.py reports what readers would see change, only that, and never breaks a publish."""
import http.client, io, json, os, subprocess, sys, tempfile, urllib.error
import indexnow as I

H = "zurg.debridmediamanager.com"
I.warn = lambda text: None  # expected here, and GitHub would show them as warnings of the run
def html(body, title="T", desc="D", nav="Menu", extra=""):
    return (f'<html><head><title>{title}</title><meta name="description" content="{desc}">{extra}</head>'
            f'<body><nav>{nav}</nav><main>{body}</main><script>v={len(nav)}</script></body></html>').encode()
def site(pages, listed=None):
    urls = listed if listed is not None else [p for p in pages if not p.endswith((".md", ".txt"))]
    pages = {**pages, "/sitemap.xml": "".join(f"<url><loc>https://{H}{u}</loc></url>" for u in urls).encode()}
    return pages.get
diff = lambda new, old: [u.removeprefix(f"https://{H}") for u in I.changed(new, old, H)]

old = {"/": html("Home"), "/android": html("App"), "/gone": html("Bye")}
assert diff(site(old), site(old)) == []
assert diff(site({**old, "/": html("Home", nav="Menu and more")}), site(old)) == [], "a menu entry is not a change to the page"
assert diff(site({**old, "/": html("Home!")}), site(old)) == ["/"]
assert diff(site({**old, "/": html("Home", title="New")}), site(old)) == ["/"]
assert diff(site({**old, "/": html("Home", desc="New")}), site(old)) == ["/"]
assert diff(site({"/": old["/"], "/android": old["/android"], "/new": html("Hi")}), site(old)) == ["/new", "/gone"]
# Only pages in the sitemap, which leaves out the 404 page and everything kept out of search.
assert diff(site({**old, "/404": html("x")}, ["/", "/android", "/gone"]), site(old)) == []

# Retype: the text is compared in the Markdown it writes beside the page, whose HTML changes with every build.
md = '<link rel="alternate" type="text/markdown" href="x">'
r = {"/a/": html("build 1", extra=md), "/a.md": b"Guide", "/b/": html("build 1", extra=md), "/b/index.md": b"Index"}
s = {"/a/": html("build 2", extra=md), "/a.md": b"Guide", "/b/": html("build 2", extra=md), "/b/index.md": b"Index, edited"}
assert diff(site(s), site(r)) == ["/b/"]
assert diff(site({**r, "/a/": html("build 2", title="Better", extra=md)}), site(r)) == ["/a/"]

# A published site that cannot be read is not "everything changed".
assert I.changed(site(old), lambda p: None, H) == []
with tempfile.TemporaryDirectory() as d:
    for p, b in {"index.html": old["/"], "android.html": html("App 2"), "sitemap.xml": site(old, ["/", "/android"])("/sitemap.xml")}.items():
        open(os.path.join(d, p), "wb").write(b)
    assert diff(I.folder(d), site({k: old[k] for k in ("/", "/android")})) == ["/android"]
    run = subprocess.run([sys.executable, I.__file__, "changed", "--site", d, "--host", "nothing.invalid"], capture_output=True, text=True)
    assert run.returncode == 0 and not run.stdout.strip() and "::warning::" in run.stderr, run

calls = []
class Ok(io.BytesIO):
    status = 202
def ok(req, timeout): calls.append(req); return Ok()
def refused(req, timeout): calls.append(req); raise urllib.error.HTTPError(req.full_url, 403, "key not found", {}, None)
def garbled(req, timeout): raise http.client.BadStatusLine("?")
assert not I.send([f"https://{H}/"], H, "k", garbled)
assert I.send([], H, "k", ok) and not calls, "nothing changed, nothing sent"
assert I.send([f"https://{H}/"], H, "k", ok)
assert json.loads(calls[0].data) == {"host": H, "key": "k", "keyLocation": f"https://{H}/k.txt", "urlList": [f"https://{H}/"]}
assert not I.send([f"https://{H}/"], H, "k", refused) and len(calls) == 2, "a refusal is a warning, not a retry"
print("indexnow.py: all checks pass")
