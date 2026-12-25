#!/usr/bin/env python3
"""Machine translation for the DMM + zurg + rex sites. English is the only language anyone writes.

The same file is in notes, zurg-site and rex-site (i18n/translate.py). Change it in one and copy it to the others.

    translate.py md   --src .      --out build/i18n   Markdown pages (notes): one translated tree per language
    translate.py html --src public --out dist         static HTML (zurg-site, rex-site): public/ plus /<lang>/ copies
    translate.py seo  --site .retype --host notes.…   after a build: hreflang on every page, one sitemap for all languages

Every English piece (a Markdown section, an HTML text block, an attribute) is translated once and kept in
i18n/cache/<lang>.json under a hash of its text, so a push only pays for the pieces it changed. Without
ANTHROPIC_TRANSLATE_KEY nothing is sent: cached pieces are used and the rest stay English. A piece whose
translation breaks code, links, tables or markup is retried, then left English. A stronger model then reads every
new translation beside its English and corrects errors of meaning (a reversed statement, a wrong number or term, a
dropped clause) before it is cached; translations cached before that are reviewed a few dollars' worth per run
(TRANSLATE_REVIEW_BUDGET), and i18n/cache/<lang>.reviewed.json records what has been. Exit code 3 means some
pieces stayed English; 4 means the Claude API itself failed (key, credit, outage). Both only after every output
file has been written. The models are called through the Claude API (pip install anthropic) with
ANTHROPIC_TRANSLATE_KEY (a repository secret); OpenRouter was dropped on 2026-12-07.
"""
import argparse, collections, concurrent.futures as cf, hashlib, html, json, os, posixpath, re, shutil, subprocess, sys, threading, time
from html.parser import HTMLParser

LANGS = {  # code: (name for the model, name in the language switcher)
    "zh": ("Simplified Chinese (zh-CN)", "中文"),
    "es": ("Spanish", "Español"),
    "ar": ("Modern Standard Arabic", "العربية"),
    "id": ("Indonesian", "Bahasa Indonesia"),
    "pt": ("Brazilian Portuguese", "Português"),
    "fr": ("French", "Français"),
    "ja": ("Japanese", "日本語"),
    "ru": ("Russian", "Русский"),
    "de": ("German", "Deutsch"),
}
ENGLISH = ("en", "English")
OG_LOCALE = {"zh": "zh_CN", "es": "es_ES", "ar": "ar_AR", "id": "id_ID", "pt": "pt_BR", "fr": "fr_FR",
             "ja": "ja_JP", "ru": "ru_RU", "de": "de_DE"}
FAMILY = ("notes.debridmediamanager.com", "zurg.debridmediamanager.com", "rex.debridmediamanager.com")
MODEL = os.environ.get("TRANSLATE_MODEL", "claude-haiku-5-5")
VERSION = "1"  # bump to translate everything again (prompt or rules changed)
# Structure checks cannot see meaning: the cache had "not already rejected" for "already rejected" (de), "watch
# list" for "wanted list" (ja) and 27.5 million for 27.6 million (zh). A stronger model reviews every translation.
REVIEW_MODEL = os.environ.get("TRANSLATE_REVIEW_MODEL", "claude-opus-5-5")  # "" turns review off
REVIEW_BUDGET = float(os.environ.get("TRANSLATE_REVIEW_BUDGET", "2"))  # USD per run for translations cached unreviewed
# USD per million input and output tokens (thinking is billed as output). The Claude API does not return a reply's
# cost the way OpenRouter did, so the review budget counts it from these.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0),
          "claude-opus-5": (5.0, 25.0), "claude-opus-4-8": (5.0, 25.0), "claude-fable-5-2": (8.0, 40.0)}
CACHE_DIR = "i18n/cache"

RULES = """You translate the public docs and web pages of DMM + zurg + rex (Debrid Media Manager, zurg and rex are \
tools for streaming a debrid or Usenet library into Plex, Jellyfin and other players) from English into {lang}.

Reply with the translation only: no preamble, no notes, no surrounding code fence.
Keep every bit of structure exactly as it is: Markdown markers, list markers and indentation, table pipes and \
columns, blank lines, HTML tags with their attributes, Retype markers (lines starting with +++, ===, !!!, and \
{{.class}} or {{#id}} attributes), and tokens like ⟦C0⟧ (copy them unchanged, each on its own line).
Keep the paragraphs as they are, one for one: translate the first line too (it is part of the text, not a title), \
never merge, split, add or drop a paragraph, and keep a closing --- line.
Translate link text and image alt text. Never change: text inside backticks, URLs and link targets, file paths, commands, config keys, environment \
variables, version numbers, sizes and other numbers.
Keep these names in English as written: zurg, rex (always lowercase), debrid, DMM, Debrid Media Manager, gatekeeper, \
Plex, Jellyfin, Emby, Kodi, Infuse, Stremio, Real-Debrid, AllDebrid, TorBox, Premiumize, Debrid-Link, Offcloud, \
Easynews, Usenet, NZB, Sonarr, Radarr, Prowlarr, Seerr, Bazarr, Whisparr, Kometa, rclone, WebDAV, Docker, \
GitHub, Discord, Reddit, Patreon, Tailscale, Caddy.
Names of buttons, menus, fields, settings, log lines and error messages that the apps show stay in English \
exactly as written, because the apps themselves are in English. Translate the sentence around them.
Write the way a friendly, experienced user would explain it: plain, short sentences, informal where the \
language usually is for software. Do not add or drop information.
Write the whole translation in {lang}, never in any other language.
{terms}"""

HTML_RULES = RULES + """

You get a JSON array of HTML fragments. Reply with a JSON array of the same length holding each fragment \
translated, in the same order. Keep every tag and attribute; translate title, alt and aria-label values."""


REVIEW_RULES = """You check {lang} translations of the docs and web pages of DMM + zurg + rex (Debrid Media Manager, \
zurg and rex are tools for streaming a debrid or Usenet library into Plex, Jellyfin and other players) against \
their English.

Find only errors of meaning: places where a reader of the {lang} would understand something different from a \
reader of the English.
- A statement reversed, weakened or strengthened (not, already, only, never, must, may, before, after).
- A wrong number, size, unit, date, version or count.
- A term translated as a different thing (a "wanted list" is not a watch list, a library is not a folder).
- A sentence, clause or list item left out, or something added that the English does not say.
- English words left untranslated that are not names, code, or labels and messages the apps show.
Leave wording, style and word order alone when the meaning is right. The translator was told to keep these in \
English: text in backticks, URLs, file paths, commands, config keys, numbers, the names zurg, rex, debrid, DMM, Plex, \
Jellyfin, Real-Debrid, TorBox, Usenet, Sonarr, Radarr and other product names, and the names of buttons, menus, \
settings, log lines and error messages, because the apps are in English. Tokens like ⟦C0⟧ stand for code blocks.
{terms} A translation that uses another rendering for these terms is an error.

You get a JSON array of items {{"i": number, "en": English, "tr": translation}}. Reply with JSON only:
{{"fixes": [{{"i": number, "wrong": "...", "right": "...", "why": "..."}}]}}
"wrong" is copied character for character from that item's translation, as short as it can be while it occurs \
there only once. "right" is the {lang} text that replaces it. Never change code spans, link targets, ⟦C0⟧ tokens \
or Markdown and HTML markup. "why" says in English what the error was, in a few words. With no errors, reply \
{{"fixes": []}}."""


# One rendering per term, so a page and the next one (and a review) agree. The DMM wanted list came back as
# five different things in Japanese, Plex's watchlist among them; debrid as デバッド.
WANTED = {"zh": "Wanted 列表", "es": "lista de deseados", "ar": "قائمة المطلوبات", "id": "daftar keinginan",
          "pt": "lista de desejados", "fr": "liste de souhaits", "ja": "Wanted リスト", "ru": "список желаемого",
          "de": "Wunschliste"}
TERMS = {l: f"Terms: the wanted list (DMM's list of titles for zurg to fetch) is always \"{w}\", never a word for a "
            "watchlist, which is Plex's and a different thing. debrid stays as written (a debrid service, debrid library)."
         for l, w in WANTED.items()}


# ---------------------------------------------------------------- model and cache

class Translator:
    def __init__(self, lang):
        self.lang, self.name = lang, LANGS[lang][0]
        self.path = os.path.join(CACHE_DIR, f"{lang}.json")
        try:
            self.cache = json.load(open(self.path, encoding="utf-8"))
        except FileNotFoundError:
            self.cache = {}
        self.used, self.failed, self.sent, self.api_error = set(), 0, 0, None
        self.key = os.environ.get("ANTHROPIC_TRANSLATE_KEY")
        self.client = None
        try:  # key -> hash of the translation that was reviewed; a retranslated piece is reviewed again
            self.reviewed = json.load(open(self.review_path, encoding="utf-8"))
        except FileNotFoundError:
            self.reviewed = {}
        self.fresh, self.fixes, self.review_error = set(), [], None

    @property
    def review_path(self):
        return os.path.join(CACHE_DIR, f"{self.lang}.reviewed.json")

    def is_reviewed(self, kind, text):
        k = self.key_of(kind, text)
        return k in self.cache and self.reviewed.get(k) == digest(self.cache[k])

    def mark_reviewed(self, kind, text):
        k = self.key_of(kind, text)
        self.reviewed[k] = digest(self.cache[k])

    def key_of(self, kind, text):
        return hashlib.sha256(f"{VERSION}\0{kind}\0{self.lang}\0{text}".encode()).hexdigest()[:20]

    def cached(self, kind, text):
        k = self.key_of(kind, text)
        hit = self.cache.get(k)
        if hit is not None and not wrong_language(hit, self.lang, text) and (
                kind != "md" or (fences(hit) == fences(text) and blocks(hit) == blocks(text))):
            self.used.add(k)
            return self.cache[k]

    def store(self, kind, text, out):
        k = self.key_of(kind, text)
        self.cache[k] = out
        self.used.add(k)
        self.fresh.add(k)

    def ask(self, system, user, max_tokens=32000, model=None):
        """The reply's text. model=REVIEW_MODEL is a review: what it spends counts against the review budget, and
        a refused key or spent credit stops reviewing, never translating (the review is not worth a page left English)."""
        if not self.key:
            raise RuntimeError("no ANTHROPIC_TRANSLATE_KEY")
        import anthropic  # only runs that translate need the SDK; the self-test and cached builds do not
        if self.client is None:
            self.client = anthropic.Anthropic(api_key=self.key, max_retries=4, timeout=600)
        review = model is not None
        messages = [{"role": "user", "content": user}]
        for attempt in range(3):  # the SDK already retries 429, 5xx and dropped connections 4 times
            try:
                if review:
                    # A refused review goes on with another model on the server instead of ending unreviewed.
                    with self.client.beta.messages.stream(model=model, max_tokens=max_tokens, system=system,
                                                          messages=messages, betas=["server-side-fallback-2026-07-01"],
                                                          fallbacks="default") as stream:
                        reply = stream.get_final_message()
                else:
                    # Translation is a copy job: no thinking (Haiku would think at its default medium effort).
                    with self.client.messages.stream(model=MODEL, max_tokens=max_tokens, system=system,
                                                     messages=messages, thinking={"type": "disabled"}) as stream:
                        reply = stream.get_final_message()
                self.sent += 1
                if review:
                    SPENT.add(cost(reply.model or model, reply.usage))
                # an empty, cut-off or refused reply fails this piece only (the caller's checks reject ""), not the run
                if reply.stop_reason in ("max_tokens", "refusal"):
                    return ""
                return "".join(b.text for b in reply.content if b.type == "text")
            except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.BadRequestError,
                    anthropic.NotFoundError) as e:
                # a bad key, no credit left ("credit balance is too low" is a 400) or a wrong model: retrying cannot help
                err = f"Claude API {e.status_code}: {str(e)[:300]}"
                if review:
                    self.review_error = err
                else:
                    self.api_error = err
                raise RuntimeError(err)
            except anthropic.APIError:
                time.sleep(min(60, 2 ** attempt * 10))
        if review:
            self.review_error = "the Claude API kept failing"
        else:
            self.api_error = "the Claude API kept failing"
        raise RuntimeError("the Claude API kept failing")

    def save(self):
        os.makedirs(CACHE_DIR, exist_ok=True)
        keep = {k: v for k, v in self.cache.items() if k in self.used}  # drop what no page uses any more
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(keep, f, ensure_ascii=False, indent=0, sort_keys=True)
            f.write("\n")
        done = {k: v for k, v in self.reviewed.items() if k in keep and v == digest(keep[k])}
        with open(self.review_path, "w", encoding="utf-8") as f:
            json.dump(done, f, indent=0, sort_keys=True)
            f.write("\n")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def cost(model, usage):
    """USD for one reply, from its token counts. An unknown model is priced as Opus 5.5."""
    inp, out = PRICES.get(model, PRICES["claude-opus-5-5"])
    tokens_in = (usage.input_tokens or 0) + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * 1.25 \
        + (getattr(usage, "cache_read_input_tokens", 0) or 0) * 0.1
    return (tokens_in * inp + (usage.output_tokens or 0) * out) / 1e6


class Spent:
    """What reviews cost this run, across languages."""
    def __init__(self):
        self.usd, self.lock = 0.0, threading.Lock()

    def add(self, usd):
        with self.lock:
            self.usd += usd

    def backlog_open(self, key):
        """Older translations are reviewed only within REVIEW_BUDGET per run. (On OpenRouter they also waited while
        the key's monthly limit ran low; a Claude API key has no limit to read.)"""
        with self.lock:
            return self.usd < REVIEW_BUDGET


SPENT = Spent()
REVIEWING = threading.Semaphore(8)  # reviews at once, across languages: the budget can only be overshot by this many


def apply_fixes(text, fixes, ok):
    """Each fix replaces its "wrong" text, which must occur exactly once, and is kept only if ok(new text) holds,
    so a review never breaks what the checks protect (code spans, links, structure, language)."""
    done = []
    for f in fixes:
        wrong, right = f.get("wrong"), f.get("right")
        if not isinstance(wrong, str) or not isinstance(right, str) or not wrong or wrong == right or text.count(wrong) != 1:
            continue
        new = text.replace(wrong, right)
        if ok(new):
            text = new
            done.append(f)
    return text, done


def review(tr, kind, items, force):
    """items: [(english, translation, ok)] → corrected translations, in order. force: review even past the budget
    (new translations); otherwise only while this run's review spending is under REVIEW_BUDGET."""
    outs = [t for _, t, _ in items]
    if not REVIEW_MODEL or not tr.key or tr.review_error or (not force and not SPENT.backlog_open(tr.key)):
        return outs, False
    system = REVIEW_RULES.format(lang=tr.name, terms=TERMS[tr.lang])
    user = json.dumps([{"i": i, "en": e, "tr": t} for i, (e, t, _) in enumerate(items)], ensure_ascii=False)
    for _ in range(2):
        try:
            with REVIEWING:
                if not force and not SPENT.backlog_open(tr.key):
                    return outs, False
                reply = json.loads(unfence(tr.ask(system, user, max_tokens=16000, model=REVIEW_MODEL)))
        except RuntimeError:
            return outs, False
        except ValueError:
            continue
        fixes = reply.get("fixes") if isinstance(reply, dict) else None
        if not isinstance(fixes, list):
            continue
        by_item = collections.defaultdict(list)
        for f in fixes:
            if isinstance(f, dict) and isinstance(f.get("i"), int) and 0 <= f["i"] < len(items):
                by_item[f["i"]].append(f)
        for i, fs in by_item.items():
            outs[i], done = apply_fixes(outs[i], fs, items[i][2])
            tr.fixes += [(kind, items[i][0], f) for f in done]
        return outs, True
    return outs, False


def unfence(s):
    s = s.strip("\n")
    m = re.fullmatch(r"```[a-z]*\n(.*)\n```", s.strip(), re.S)
    return m.group(1) if m else s


# ---------------------------------------------------------------- Markdown

FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


def split_front_matter(text):
    m = re.match(r"---\n(.*?\n)---\n", text, re.S)
    return (m.group(1), text[m.end():]) if m else ("", text)


def protect_code(chunk):
    """Fenced code blocks become ⟦Cn⟧ lines; the model never sees them."""
    lines, out, blocks, i = chunk.split("\n"), [], [], 0
    while i < len(lines):
        m = FENCE.match(lines[i])
        if not m:
            out.append(lines[i]); i += 1; continue
        indent, fence, j = m.group(1), m.group(2), i + 1
        while j < len(lines) and not re.match(rf"^\s*{re.escape(fence[0])}{{{len(fence)},}}\s*$", lines[j]):
            j += 1
        blocks.append("\n".join(lines[i:j + 1]))
        out.append(f"{indent}⟦C{len(blocks) - 1}⟧")
        i = j + 1
    return "\n".join(out), blocks


def restore_code(text, blocks):
    for n, block in enumerate(blocks):
        text = re.sub(rf"^[^\n]*⟦C{n}⟧[^\n]*$", lambda _: block, text, count=1, flags=re.M)
    return text


def sections(body):
    """Split at headings outside code, then cut long sections at blank lines (outside code and tables)."""
    lines, parts, cur, fence = body.split("\n"), [], [], None
    for line in lines:
        m = FENCE.match(line)
        if fence is None and m:
            fence = m.group(2)[0]
        elif fence and re.match(rf"^\s*{re.escape(fence)}{{3,}}\s*$", line):
            fence = None
        elif fence is None and HEADING.match(line) and cur:
            parts.append(cur); cur = []
        cur.append(line)
    parts.append(cur)
    out = []
    for p in parts:
        piece, words, fence = [], 0, None
        for line in p:
            m = FENCE.match(line)
            if fence is None and m:
                fence = m.group(2)[0]
            elif fence and re.match(rf"^\s*{re.escape(fence)}{{3,}}\s*$", line):
                fence = None
            if fence is None and line.strip() == "" and words > 1200 and not (piece and piece[-1].lstrip().startswith("|")):
                out.append("\n".join(piece)); piece, words = [], 0
            piece.append(line); words += len(line.split())
        out.append("\n".join(piece))
    return out


def retype_slug(heading, seen):
    t = re.sub(r"\s*\{[#.][^}]*\}\s*$", "", heading)
    t = re.sub(r"\[!\w+[^\]]*\]", "", t)
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = t.replace("`", "").replace("*", "").lower().strip()
    t = re.sub(r"[^\w\s-]", "", t).replace(" ", "-")
    n = seen.get(t, 0)
    seen[t] = n + 1
    return t if n == 0 else f"{t}-{n}"


# a span may wrap onto the next line (not past a blank one); the source has `... Access is\ndenied.`
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)((?:(?!\n[ \t]*\n).)+?)(?<!`)\1(?!`)", re.S)


def fences(text):
    return sum(1 for l in text.split("\n") if l.lstrip().startswith(("```", "~~~")))


def blocks(text):
    """How many paragraphs (runs of lines between blank lines, a code block counting as one line) a section has.
    The model left out the sentence that opens a section 172 times and a closing --- 193 times in the notes
    cache, and wrote a line of its own on top of others; every one kept its code spans, links and tables."""
    return sum(1 for p in re.split(r"\n[ \t]*\n", protect_code(text)[0]) if p.strip())


def shape(text):
    """What a translation must keep: headings, tables, Retype markers, code spans, link targets, placeholders."""
    lines = text.split("\n")
    return {
        "headings": [HEADING.match(l).group(1) for l in lines if HEADING.match(l)],
        "table rows": [len(re.findall(r"(?<!\\)\|", CODE_SPAN.sub("", l))) for l in lines if l.lstrip().startswith("|")],
        "markers": [l.strip()[:3] for l in lines if l.strip()[:3] in ("+++", "===", "!!!")],
        "code spans": sorted(re.sub(r"\s+", " ", m.group(0)) for m in CODE_SPAN.finditer(text)),
        "link targets": sorted(re.findall(r"\]\(([^)\s]+)", text)),
        "placeholders": sorted(re.findall(r"⟦C\d+⟧", text)),
        "code fences": fences(text),  # the model has wrapped its answer in a fence, then written a note and redone it
        "paragraphs": blocks(text),
        "bold": text.count("**") % 2,  # "**TV Shows»" and "**18 768`": a bold run the model never closed
    }


# Words and letters common in one of these languages and rare in the others. The model has answered a Chinese
# page in German, a Japanese one in Spanish, a Russian one with "I don't see any text", and slipped single
# German lines and its own notes ("Wait, I should not wrap in a code fence") into translated sections.
COMMON = {
    "en": ("the and with you your this that is are not for when from it can", ""),
    "de": ("und nicht mit der die das ist auf dich wenn oder eine wird für auch werden eines sich wie dem", "ßäö"),
    "es": ("el los las del con una está también puedes pero cuando", "ñ¿¡"),
    "pt": ("você não uma os está também seu sua dos ao em quando mas", "ãõ"),
    "fr": ("les est pour avec une vous pas dans et sur ce qui", "œèù"),
    "id": ("dan yang untuk dengan tidak ini itu atau bisa kamu dari akan jika", ""),
}
COMMON = {l: (re.compile(rf"\b({'|'.join(w.split())})\b", re.I), re.compile(f"[{m}]", re.I) if m else None)
          for l, (w, m) in COMMON.items()}
SCRIPT = {"zh": re.compile(r"[\u4e00-\u9fff]"), "ja": re.compile(r"[\u3040-\u30ff]"),  # ja: kana, not only kanji
          "ar": re.compile(r"[\u0600-\u06ff]"), "ru": re.compile(r"[\u0400-\u04ff]")}
LATIN_WORD = re.compile(r"[A-Za-zÀ-ÿ]+")
KANA = SCRIPT["ja"]
# short Spanish, French and Portuguese words Indonesian never uses ("para" is Indonesian too)
# the model talking to itself: "Wait, I should not wrap in a code fence. Correct output:"
CHATTER = re.compile(r"\b(code fence|preamble|correct output|correcting|translat\w*|I should|I need to|let me|here is the|"
                     r"here's the|the input)\b|^\W*(wait|hmm|oops|ah),", re.I | re.M)
# Our retry hint ("An earlier translation was rejected: code spans differ. ... keep the structure exactly.")
# came back translated as the last paragraph of 114 cached sections, in all nine languages.
RETRY_ECHO = {
    "zh": r"(译文|翻译).{0,12}(拒绝|退回|驳回)",
    "es": r"traducción (anterior|previa) (fue|ha sido) rechazada",
    "ar": r"(رُ?فضت|تم رفض) (ال)?ترجمة (ال)?سابقة",
    "id": r"terjemahan sebelumnya ditolak",
    "pt": r"tradução anterior foi (rejeitada|recusada)",
    "fr": r"traduction (précédente|antérieure) a été (rejetée|refusée)",
    "ja": r"(以前|前回|先ほど)の翻訳は.{0,40}(却下|差し戻)",
    "ru": r"предыдущий перевод был отклон[её]н",
    "de": r"(frühere|vorherige) Übersetzung wurde (abgelehnt|zurückgewiesen)",
}
RETRY_ECHO = {l: re.compile(p, re.I) for l, p in RETRY_ECHO.items()}
ROMANCE = re.compile(r"\b(de|la|las|el|los|en|y|que|con|del|por|le|les|du|des|et|em|um|uma)\b", re.I)


def language_scores(t):
    return {l: len(w.findall(t)) + (2 * len(m.findall(t)) if m else 0) for l, (w, m) in COMMON.items()}


def wrong_language(out, lang, src=None):
    """Why `out` is not in `lang`, or None. Code, links, tags, URLs and what stays English (bold UI names,
    quoted messages) don't count. The whole text is checked, then every line and table cell on its own.
    With the English `src`, a reply with none of the target script may only hold words from `src`, the names
    kept as they are: "Free" came back as "Kostenlos" on a Japanese page, too short to tell by its words."""
    t = re.sub(r"```.*?```|`[^`]*`|\]\([^)]*\)|<[^>]+>|https?://\S+|⟦C\d+⟧|\*\*[^*]*\*\*|\"[^\"]{0,300}\"", " ", out, flags=re.S)
    if lang in SCRIPT and src is not None and not SCRIPT[lang].search(t):
        new = {w.lower() for w in LATIN_WORD.findall(t)} - {w.lower() for w in LATIN_WORD.findall(src)}
        if new:
            return f"not in {LANGS[lang][0]}: {' '.join(sorted(new))[:40]}"
    if lang in RETRY_ECHO and (m := RETRY_ECHO[lang].search(out)) and (src is None or "translation was rejected" not in src.lower()):
        return f"our retry hint, translated: {m.group(0)}"
    for m in CHATTER.finditer(t):
        if src is None or m.group(0).lower() not in src.lower():
            return f"the model's own note: {m.group(0)}"
    if lang == "zh" and len(KANA.findall(t)) > 0.2 * len(SCRIPT["zh"].findall(t)) + 2:
        return "Japanese, not Chinese"  # Japanese uses the same characters, plus kana
    if lang == "id" and src is not None:  # Indonesian has no accents: Spanish slipped in with few common words
        accented = {w.lower() for w in LATIN_WORD.findall(t) if re.search(r"[À-ÖØ-öø-ÿ]", w)}
        accented -= {w.lower() for w in LATIN_WORD.findall(src)}
        romance = {w.lower() for w in ROMANCE.findall(t)} - {w.lower() for w in LATIN_WORD.findall(src)}
        if accented or re.search(r"[¿¡]", t) or len(romance) >= 2:  # "Ver en las apps de Plex" for a heading
            return f"not in Indonesian: {' '.join(sorted(accented | romance))[:40] or '¿ ¡'}"
    if lang in SCRIPT:
        words = re.findall(r"[^\W\d_]+", SCRIPT[lang].sub(" ", t))  # words in any other script
        if len(words) >= 12 and len(SCRIPT[lang].findall(t)) < 0.15 * len(words):
            return f"not in {LANGS[lang][0]}"
    elif len(re.findall(r"[^\W\d_A-Za-zÀ-ÿ]", t)) > 20:
        return f"not in {LANGS[lang][0]}"
    elif len(LATIN_WORD.findall(t)) >= 12:
        score = language_scores(t)
        other = max((l for l in score if l != lang), key=score.get)
        if score[other] >= 4 and score[other] > 2 * score[lang]:
            return f"reads as {other}, not {lang}"
    for piece in re.split(r"[\n|]", t):
        words = LATIN_WORD.findall(piece)
        if len(words) < 3 or (lang in SCRIPT and SCRIPT[lang].search(piece)):
            continue
        score = language_scores(piece)
        own = score.get(lang, 0)
        if len(words) >= 6 and score["en"] >= 3 and own == 0 and not piece.lstrip().startswith((">", "![")):
            # a > line quotes a message; an English alt text is better than a whole section in English
            return f"English line: {piece.strip()[:50]}"
        for l, n in score.items():
            if l not in ("en", lang) and n >= (2 if lang in SCRIPT else 3) and n > 2 * max(own, score["en"]):
                return f"line reads as {l}: {piece.strip()[:50]}"


def check(src, out, lang=None):
    if not out.strip():
        return "empty reply"
    if lang and (bad := wrong_language(out, lang, src)):
        return bad
    ratio = len(out) / max(1, len(src))
    if not 0.2 < ratio < 4:
        return f"length ratio {ratio:.2f}"
    a, b = shape(src), shape(out)
    for k in a:
        if k == "code spans":  # every span must survive; an extra pair of backticks around a name is harmless
            missing = collections.Counter(a[k]) - collections.Counter(b[k])
            if missing:
                return f"code spans differ ({next(iter(missing))[:40]})"
        elif a[k] != b[k]:
            return f"{k} differ"


def family_link(url, lang):
    """Point a link at another family site to the same page in this language."""
    m = re.match(r"https://(" + "|".join(map(re.escape, FAMILY)) + r")(/[^\s)\"'#?]*)?(.*)$", url)
    if not m:
        return url
    path = m.group(2) or "/"
    last = path.rsplit("/", 1)[-1]
    if "." in last and not last.endswith(".html"):
        return url  # a file, not a page
    if re.match(rf"^/({'|'.join(LANGS)})(/|$)", path):
        return url
    return f"https://{m.group(1)}/{lang}{path}{m.group(3)}"


def paragraphs(chunk):
    """The chunk cut after each blank line outside code blocks; "".join gives it back."""
    parts, cur, fence = [], "", False
    for line in chunk.splitlines(keepends=True):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        cur += line
        if not fence and not line.strip() and cur.strip():
            parts.append(cur); cur = ""
    return parts + [cur] if cur else parts


def translate_md_chunk(tr, chunk):
    if not re.search(r"[A-Za-z]", re.sub(r"`[^`]*`", "", protect_code(chunk)[0])):
        return chunk
    hit = tr.cached("md", chunk)
    if hit is not None:
        return hit if tr.is_reviewed("md", chunk) else review_md(tr, chunk, hit, force=False)
    masked, blocks = protect_code(chunk)
    system, user, err = RULES.format(lang=tr.name, terms=TERMS[tr.lang]), masked, None
    for _ in range(3):
        if not tr.key:
            break
        try:
            out = unfence(tr.ask(system, user))
        except RuntimeError as e:
            err = str(e); break
        err = check(masked, out, tr.lang)
        if not err:
            lead, trail = chunk[:len(chunk) - len(chunk.lstrip("\n"))], chunk[len(chunk.rstrip("\n")):]
            out = lead + restore_code(out.strip("\n"), blocks) + trail
            tr.store("md", chunk, out)
            return review_md(tr, chunk, out, force=True)
        # in the system prompt, never beside the text: there the model translated the hint along with the section
        system = (RULES.format(lang=tr.name, terms=TERMS[tr.lang]) + f"\n\nAn earlier translation of this text was rejected: {err}. Reply with "
                  f"the {tr.name} translation only, without repeating the English, and keep the structure exactly. "
                  "Do not mention this rejection in your reply.")
    pieces = paragraphs(chunk) if tr.key and not tr.api_error else []
    if len(pieces) > 1:  # a long section the model keeps breaking goes again a paragraph at a time
        outs = [translate_md_chunk(tr, p) for p in pieces]
        joined = "".join(p if o is None else o for p, o in zip(pieces, outs))
        if None not in outs:
            tr.store("md", chunk, joined)
            if all(tr.is_reviewed("md", p) for p, o in zip(pieces, outs) if o != p):
                tr.mark_reviewed("md", chunk)  # its paragraphs were reviewed one by one
        return joined
    if tr.key:
        tr.failed += 1
        print(f"  [{tr.lang}] left English: {err}: {chunk.strip()[:70]!r}", file=sys.stderr)
    return None


def review_md(tr, chunk, out, force):
    """The section reviewed beside its English (code blocks masked, as the translator saw it), then cached."""
    src, blocks = protect_code(chunk)
    masked, oblocks = protect_code(out)
    if oblocks != blocks:
        return out
    (new,), ok = review(tr, "md", [(src.strip("\n"), masked.strip("\n"), lambda t: not check(src, t, tr.lang))], force)
    if not ok:
        return out
    lead, trail = out[:len(out) - len(out.lstrip("\n"))], out[len(out.rstrip("\n")):]
    tr.store("md", chunk, lead + restore_code(new, blocks) + trail)
    tr.mark_reviewed("md", chunk)
    return tr.cache[tr.key_of("md", chunk)]


def string_ok(kind, src, lang):
    """What a fixed short string must still pass: the same checks as when it was translated."""
    def ok(t):
        if wrong_language(t, lang, src):
            return False
        if kind == "html":
            return html_shape(src) == html_shape(t)
        return sorted(re.findall(r"`[^`]*`|\{[#.][^}]*\}|\[![^\]]*\]|\]\([^)]*\)", src)) == \
            sorted(re.findall(r"`[^`]*`|\{[#.][^}]*\}|\[![^\]]*\]|\]\([^)]*\)", t))
    return ok


def review_strings(tr, kind, strings):
    todo = [s for s in dict.fromkeys(strings) if tr.cached(kind, s) is not None and not tr.is_reviewed(kind, s)]
    fresh = [s for s in todo if tr.key_of(kind, s) in tr.fresh]  # translated this run: always reviewed
    old = [s for s in todo if tr.key_of(kind, s) not in tr.fresh]
    for batch, force in [(fresh[i:i + 40], True) for i in range(0, len(fresh), 40)] + \
                        [(old[i:i + 40], False) for i in range(0, len(old), 40)]:
        outs, ok = review(tr, kind, [(s, tr.cached(kind, s), string_ok(kind, s, tr.lang)) for s in batch], force)
        if not ok:
            continue
        for s, o in zip(batch, outs):
            tr.store(kind, s, o)
            tr.mark_reviewed(kind, s)


def translate_strings(tr, kind, strings, rules):
    """Short strings (front matter, nav labels, HTML fragments), in batches as a JSON array."""
    todo = [s for s in dict.fromkeys(strings) if tr.cached(kind, s) is None]
    batches = [todo[i:i + 40] for i in range(0, len(todo), 40)] if tr.key else []
    with cf.ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda batch: translate_batch(tr, kind, batch, rules), batches))
    for s in todo:
        if tr.cached(kind, s) is None and tr.key:
            tr.failed += 1
            print(f"  [{tr.lang}] left English: {s[:70]!r}", file=sys.stderr)
    review_strings(tr, kind, strings)
    return {s: (tr.cached(kind, s) or s) for s in strings}


def translate_batch(tr, kind, batch, rules):
    for attempt in range(3):
        try:
            out = json.loads(unfence(tr.ask(rules.format(lang=tr.name, terms=TERMS[tr.lang]), json.dumps(batch, ensure_ascii=False))))
        except RuntimeError:
            break
        except ValueError:  # not JSON: ask again
            continue
        if isinstance(out, list) and len(out) == len(batch) and all(isinstance(x, str) for x in out):
            for s, t in zip(batch, out):
                if (kind != "html" or html_shape(s) == html_shape(t)) and not wrong_language(t, tr.lang, s):
                    tr.store(kind, s, t)
            break


FM_KEYS = ("label", "title", "description")
LABEL_RULES = RULES + """

You get a JSON array of short texts (page titles, headings, menu labels). Reply with a JSON array of their \
translations, same length and order. Keep any backticks, Markdown links and {{#id}} or [!badge] parts as they are."""


def known_title(tr, text):
    """A link the model left as another page's English title ("rex with your own app") gets that title's
    translation, from the page titles and headings already translated."""
    for kind in ("fm", "heading"):
        hit = tr.cached(kind, text)
        if hit and "{" not in hit:
            return hit
    return text


def md_page(tr, text):
    fm, body = split_front_matter(text)
    if fm:
        unquote = lambda v: v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"" else v
        vals = [unquote(m.group(2).strip()) for m in re.finditer(rf"^({'|'.join(FM_KEYS)}):\s*(.+)$", fm, re.M)]
        done = translate_strings(tr, "fm", vals, LABEL_RULES)
        # always quoted: a translated label often gains a colon, which breaks unquoted YAML
        fm = re.sub(rf"^({'|'.join(FM_KEYS)}):\s*(.+)$", lambda m: f"{m.group(1)}: " + json.dumps(done.get(unquote(m.group(2).strip()), unquote(m.group(2).strip())), ensure_ascii=False), fm, flags=re.M)
    # A section starts with its heading. Headings go as short strings of their own (a model sometimes drops
    # the heading of a section that is all table) and come back with the English anchor, so #links still land.
    heads, rests = [], []
    for c in sections(body):
        first, _, rest = c.partition("\n")
        m = HEADING.match(first)
        heads.append(m if m else None)
        rests.append(rest if m else c)
    titles = translate_strings(tr, "heading", [m.group(2) for m in heads if m], LABEL_RULES)
    with cf.ThreadPoolExecutor(6) as ex:
        outs = list(ex.map(lambda c: translate_md_chunk(tr, c), rests))
    seen, result = {}, []
    for m, src, out in zip(heads, rests, outs):
        if m:
            hid = retype_slug(m.group(2), seen)
            title = titles.get(m.group(2), m.group(2))
            result.append(f"{m.group(1)} {title}" + ("" if title == m.group(2) or re.search(r"\{#[^}]*\}\s*$", title) else f" {{#{hid}}}"))
        text = src if out is None else out
        masked, blocks = protect_code(text)
        masked = re.sub(r"(?<!!)\[([^\]\n]+)\]\(", lambda x: f"[{known_title(tr, x.group(1))}](", masked)
        masked = re.sub(r"(\]\()([^)\s]+)", lambda x: x.group(1) + family_link(x.group(2), tr.lang), masked)
        result.append(restore_code(masked, blocks))
    return (f"---\n{fm}---\n" if fm else "") + "\n".join(result)


def run_md(src, out, langs):
    files = sorted(os.path.relpath(os.path.join(d, f), src) for d, ds, fs in os.walk(src)
                   for f in fs if f.endswith(".md") and f != "README.md"
                   if not re.match(rf"(node_modules|\.retype[^/]*|\.git|i18n|{re.escape(os.path.relpath(out, src))})(/|$)", os.path.relpath(d, src)))
    skip = rf"(node_modules|\.retype[^/]*|\.git|\.github|i18n|{re.escape(os.path.relpath(out, src))})(/|$)"
    others = sorted(os.path.relpath(os.path.join(d, f), src) for d, ds, fs in os.walk(src) for f in fs
                    if os.path.relpath(d, src) != "." and not f.endswith(".md") and not re.match(skip, os.path.relpath(d, src)))

    def one(lang):
        tr = Translator(lang)
        dest = os.path.join(out, lang)
        shutil.rmtree(dest, ignore_errors=True)
        with cf.ThreadPoolExecutor(3) as ex:
            pages = list(ex.map(lambda rel: md_page(tr, open(os.path.join(src, rel), encoding="utf-8").read()), files))
        for rel, page in zip(files, pages):
            os.makedirs(os.path.dirname(os.path.join(dest, rel)) or dest, exist_ok=True)
            open(os.path.join(dest, rel), "w", encoding="utf-8").write(page)
        for rel in others:  # images, includes, data files the pages link to
            os.makedirs(os.path.dirname(os.path.join(dest, rel)), exist_ok=True)
            shutil.copy2(os.path.join(src, rel), os.path.join(dest, rel))
        write_retype_yml(tr, src, dest)
        tr.save()
        print(f"{lang}: {len(files)} pages, {tr.sent} requests, {tr.failed} left English", file=sys.stderr)
        report_review(tr)
        return tr
    with cf.ThreadPoolExecutor(len(langs) or 1) as ex:
        return list(ex.map(one, langs))


def lang_menu(current, link):
    items = "".join(f"\n      - text: {n}\n        link: {link(c)}" for c, n in [ENGLISH] + [(c, v[1]) for c, v in LANGS.items()] if c != current)
    name = dict([ENGLISH] + [(c, v[1]) for c, v in LANGS.items()])[current]
    return f"\n  - text: {name}\n    icon: globe\n    items:{items}\n"


MENU = re.compile(r"\n  - text: [^\n]+\n    icon: globe\n    items:(\n      - text: [^\n]+\n        link: [^\n]+)+\n")


def write_retype_yml(tr, src, dest):
    y = MENU.sub("\n", open(os.path.join(src, "retype.yml"), encoding="utf-8").read())
    texts = re.findall(r"^\s*- text:\s*(.+)$", y, re.M)
    done = translate_strings(tr, "fm", texts, LABEL_RULES)
    y = re.sub(r"^(\s*- text:\s*)(.+)$", lambda m: m.group(1) + done.get(m.group(2), m.group(2)), y, flags=re.M)
    y = re.sub(r"^(\s*link:\s*)(\S+)", lambda m: m.group(1) + family_link(m.group(2), tr.lang), y, flags=re.M)
    url = re.search(r"^url:\s*(\S+)", y, re.M).group(1).rstrip("/")
    y = re.sub(r"^url:.*$", f"url: {url}/{tr.lang}", y, flags=re.M)
    y = re.sub(r"^output:.*$", f"output: .retype-{tr.lang}", y, flags=re.M)
    y = re.sub(r"^locale:.*\n", "", y, flags=re.M) + f"locale: {tr.lang}\n"
    y = re.sub(r"^links:\n", "links:" + lang_menu(tr.lang, lambda c: f"{url}/{'' if c == 'en' else c + '/'}#lang") + "\n", y, count=1, flags=re.M)
    open(os.path.join(dest, "retype.yml"), "w", encoding="utf-8").write(y)


# ---------------------------------------------------------------- HTML

INLINE = {"a", "abbr", "b", "br", "code", "em", "i", "img", "kbd", "mark", "s", "small", "span", "strong", "sub", "sup", "time", "u", "wbr", "svg", "path"}
SKIP = {"script", "style", "pre", "noscript", "template", "textarea", "svg"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
ATTRS = ("title", "alt", "aria-label", "placeholder")
META = re.compile(r"^(description|og:title|og:description|twitter:title|twitter:description|og:image:alt|twitter:image:alt)$")


def html_shape(s):
    return (re.findall(r"</?([a-zA-Z0-9]+)", s), sorted(re.findall(r'(?:href|src)="([^"]*)"', s)),
            sorted(re.findall(r"<code>(.*?)</code>", s, re.S)))


class Segments(HTMLParser):
    """Finds the text blocks to translate as character ranges, so everything else stays byte for byte."""
    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text, self.starts, self.stack, self.blocks, self.attrs, self.skip = text, [0], [], [], [], 0
        for line in text.split("\n"):
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.feed(text); self.close()

    def at(self):
        line, col = self.getpos()
        return self.starts[line - 1] + col

    def handle_starttag(self, tag, attrs):
        start = self.at()
        end = start + len(self.get_starttag_text())
        a = dict(attrs)
        if tag == "meta" and META.match(a.get("name") or a.get("property") or "") and a.get("content"):
            self.attrs.append((start, end, "content"))
        for k in ATTRS:
            if a.get(k) and re.search(r"[A-Za-z]", a[k]):
                self.attrs.append((start, end, k))
        if tag in VOID:
            return
        if self.stack and tag not in INLINE:
            self.stack[-1]["leaf"] = False
        if tag in SKIP:
            self.skip += 1
        self.stack.append({"tag": tag, "inner": end, "leaf": True, "text": False, "kids": []})

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in VOID or not any(e["tag"] == tag for e in self.stack):
            return
        while self.stack:
            e = self.stack.pop()
            if e["tag"] in SKIP:
                self.skip -= 1
            if e["tag"] == tag:
                break
        if e["leaf"] and e["text"] and e["tag"] not in INLINE and e["tag"] not in SKIP and not self.skip:
            self.blocks.append((e["inner"], self.at()))
        elif not e["leaf"] and not self.skip:
            self.blocks += e["kids"]  # a link or span with text sitting beside blocks is a piece of its own
        if e["text"] and self.stack and e["tag"] in INLINE and e["tag"] not in SKIP:
            self.stack[-1]["kids"].append((e["inner"], self.at()))
        if e["text"] and self.stack:
            self.stack[-1]["text"] = True
            if e["tag"] not in INLINE:
                self.stack[-1]["leaf"] = False

    def handle_data(self, data):
        if self.stack and not self.skip and re.search(r"[A-Za-z]", data):
            self.stack[-1]["text"] = True


def page_link(value, page, lang):
    """Rewrite one href/src on a translated page: pages move under /<lang>/, files stay where they are."""
    if re.match(r"^(#|mailto:|javascript:|data:|tel:)", value):
        return value
    if re.match(r"^https?://", value):
        return family_link(value, lang)
    if not value.startswith("/"):
        joined = posixpath.normpath(posixpath.join(posixpath.dirname("/" + page), value))
        value = joined + ("/" if value.endswith("/") and not joined.endswith("/") else "")
    path = re.split(r"[?#]", value)[0]
    last = path.rsplit("/", 1)[-1]
    if path.endswith("/") or last.endswith(".html") or "." not in last:
        return f"/{lang}{value}"
    return value


def pretty(page):
    """The URL a page is served at: Pages answers /x.html with a redirect to /x, and Google wants the final URL."""
    return "/" + re.sub(r"\.html$", "", re.sub(r"(^|/)index\.html$", r"\1", page))


def served_href(value):
    """A link to one of our pages as the URL Pages serves (x.html answers with a 308 to x)."""
    if re.match(r"^[a-z]+:", value) and not re.match(r"^https://(" + "|".join(map(re.escape, FAMILY)) + r")/", value):
        return value
    path, rest = re.match(r"^([^?#]*)(.*)$", value).groups()
    path = re.sub(r"(^|/)index\.html$", r"\1", path)
    return re.sub(r"\.html$", "", path) + rest if path.endswith(".html") else path + rest


def lang_bar(page, host):
    missing = page.endswith("404.html")  # a not-found page: no translations to name, switch to each home page
    url = "/" if missing else pretty(page)
    links = " · ".join(f'<a href="{"" if c == "en" else "/" + c}{url}" hreflang="{c}" lang="{c}">{n}</a>'
                       for c, n in [ENGLISH] + [(c, v[1]) for c, v in LANGS.items()])
    alt = "" if missing else "".join(
        f'<link rel="alternate" hreflang="{c}" href="https://{host}{"" if c == "en" else "/" + c}{url}">'
        for c in ["en"] + list(LANGS)) + f'<link rel="alternate" hreflang="x-default" href="https://{host}{url}">'
    bar = ('<nav class="i18n-langs" aria-label="Language" style="text-align:center;padding:18px 16px 28px;'
           f'font-size:13px;line-height:2;opacity:.75">{links}</nav>')
    style = ('<style>[dir=rtl] pre,[dir=rtl] code,[dir=rtl] .mono{direction:ltr;unicode-bidi:isolate}'
             '.i18n-langs a{color:inherit;white-space:nowrap}</style>')
    return alt + style, bar


def html_page(tr, text, page, host):
    seg = Segments(text)
    blocks = [text[a:b] for a, b in seg.blocks]
    attrs = []
    for s, e, k in seg.attrs:
        if any(a <= s and e <= b for a, b in seg.blocks):
            continue  # inside a block: the model translates it with the block
        m = re.search(rf'\s{k}="([^"]*)"', text[s:e])
        if m:
            attrs.append((s + m.start(1), s + m.end(1)))
    done = translate_strings(tr, "html", blocks + [html.unescape(text[a:b]) for a, b in attrs], HTML_RULES) if tr else {}
    edits = [(a, b, done.get(text[a:b], text[a:b])) for a, b in seg.blocks]
    edits += [(a, b, html.escape(done.get(html.unescape(text[a:b]), html.unescape(text[a:b])), quote=True)) for a, b in attrs]
    out = text
    for a, b, new in sorted(edits, reverse=True):
        out = out[:a] + new + out[b:]
    if tr:
        out = re.sub(r'(\s(?:href|src)=")([^"]*)(")', lambda m: m.group(1) + page_link(m.group(2), page, tr.lang) + m.group(3), out)
        out = re.sub(r'(<meta[^>]+property="og:url"[^>]+content=")([^"]*)', lambda m: m.group(1) + family_link(m.group(2), tr.lang), out)
        # link previews (Facebook, Discord, LinkedIn) read the page's language from og:locale
        loc = f'<meta property="og:locale" content="{OG_LOCALE[tr.lang]}">'
        out = re.sub(r'<meta property="og:locale"[^>]*>', loc, out) if 'property="og:locale"' in out else out.replace("</head>", loc + "</head>", 1)
        out = localize_ld(tr, out)
        out = re.sub(r"<html([^>]*?)\slang=\"en\"", lambda m: f'<html{m.group(1)} lang="{tr.lang}"' + (' dir="rtl"' if tr.lang == "ar" else ""), out, count=1)
    out = re.sub(r'(<a\s[^>]*?href=")([^"]*)(")', lambda m: m.group(1) + served_href(m.group(2)) + m.group(3), out)
    head, bar = lang_bar(page, host)
    out = out.replace("</head>", head + "</head>", 1)
    out = out.replace("</footer>", bar + "</footer>", 1) if "</footer>" in out else out.replace("</body>", bar + "</body>", 1)
    return out


LD = re.compile(r'(<script type="application/ld\+json">\s*)(.*?)(\s*</script>)', re.S)


def localize_ld(tr, text):
    """The page's JSON-LD in the reader's language: descriptions, a video's name, and breadcrumbs that lead to the
    translated pages. Names and addresses of the site and the software stay: they are the same thing in any language."""
    blocks = [json.loads(m.group(2)) for m in LD.finditer(text)]
    nodes = [n for b in blocks for n in (b if isinstance(b, list) else b.get("@graph", [b])) if n["@type"] != "WebSite"]
    offers = [n["offers"] for n in nodes if "offers" in n]
    spots = [(n, k) for n in nodes + offers for k in ("description", "category") if k in n]
    spots += [(n, "name") for n in nodes if n["@type"] in ("WebPage", "VideoObject")]
    for n in nodes:
        crumbs = n.get("itemListElement", [])
        spots += [(c, "name") for c in crumbs[1:]]  # the first is the site's own name
        for c in crumbs:
            c["item"] = family_link(c["item"], tr.lang)
        if "downloadUrl" in n:
            n["downloadUrl"] = family_link(n["downloadUrl"], tr.lang)
        if n["@type"] == "WebPage":
            n["@id"] = n["url"] = family_link(n["url"], tr.lang)
        if n["@type"] in ("WebPage", "VideoObject"):
            n["inLanguage"] = tr.lang
    done = translate_strings(tr, "html", [n[k] for n, k in spots], HTML_RULES)
    for n, k in spots:
        n[k] = html.unescape(done[n[k]])
    left = iter(blocks)
    return LD.sub(lambda m: m.group(1) + json.dumps(next(left), ensure_ascii=False).replace("<", "\\u003c") + m.group(3), text)


def run_html(src, out, langs, host):
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(src, out)
    pages = sorted(os.path.relpath(os.path.join(d, f), src) for d, _, fs in os.walk(src) for f in fs if f.endswith(".html"))
    for p in pages:
        open(os.path.join(out, p), "w", encoding="utf-8").write(html_page(None, open(os.path.join(src, p), encoding="utf-8").read(), p, host))
    def one(lang):
        tr = Translator(lang)
        for p in pages:
            dest = os.path.join(out, lang, p)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            open(dest, "w", encoding="utf-8").write(html_page(tr, open(os.path.join(src, p), encoding="utf-8").read(), p, host))
        tr.save()
        print(f"{lang}: {len(pages)} pages, {tr.sent} requests, {tr.failed} left English", file=sys.stderr)
        report_review(tr)
        return tr
    with cf.ThreadPoolExecutor(len(langs) or 1) as ex:
        done = list(ex.map(one, langs))
    seo(out, host, langs, src)
    return done


def report_review(tr):
    left = sum(1 for k in tr.used if tr.reviewed.get(k) != digest(tr.cache[k]))
    print(f"{tr.lang}: {len(tr.fixes)} errors of meaning fixed, {left} of {len(tr.used)} pieces not reviewed yet"
          + (f" (review stopped: {tr.review_error})" if tr.review_error else ""), file=sys.stderr)
    if tr.review_error:
        print(f"::warning::{tr.lang}: reviews stopped: {tr.review_error[:200]}", file=sys.stderr)
    for kind, src, f in tr.fixes:
        print(f"  [{tr.lang}] fixed {f.get('why', '')!s:.60}: {f['wrong'][:60]!r} -> {f['right'][:60]!r}", file=sys.stderr)


# ---------------------------------------------------------------- search engines

def git_dates(src):
    """{source file: (first commit day, last commit day)}, in UTC, for the English sources, from one git log. A shallow
    clone would date every page with the newest commit, so it gives nothing: no date beats a wrong one."""
    def git(*args):
        r = subprocess.run(["git", "-C", src, "-c", "core.quotepath=off", *args], capture_output=True, text=True,
                           env={**os.environ, "TZ": "UTC"})
        return r.stdout if r.returncode == 0 else ""
    if git("rev-parse", "--is-shallow-repository").strip() != "false":
        print("::warning::no full git history: pages are published without dates", file=sys.stderr)
        return {}
    dates, names, prefix = {}, {}, git("rev-parse", "--show-prefix").strip()
    # Newest first. -c: a merge lists only what it changed itself (a conflict resolved by hand). -B gives a page
    # that was replaced by other text a score (M099): a copy of it made in that commit is where it moved to, with a
    # redirect stub left behind. A copy of a page that stayed as it was is a new page.
    for commit in git("log", "-c", "--format=@%cd", "--date=short-local", "--name-status", "-B", "-M").split("@")[1:]:
        day, *lines = commit.split("\n")
        changes = [line.split("\t") for line in lines if line]
        moved = {p[0] for status, *p in changes if status[0] == "R" or status[0] == "M" and status[1:].isdigit()}
        for status, *paths in changes:
            now = names.get(paths[-1], paths[-1])  # the name this file has today
            if status not in ("R100", "C100") or paths[0] not in moved:  # moved is not edited
                dates[now] = (day, dates.get(now, (day, day))[1])
        # From here back, the old name means this file. Only now: a stub at that name in this commit is another file.
        names.update({paths[0]: names.get(paths[1], paths[1]) for status, *paths in changes if len(paths) == 2 and paths[0] in moved})
    return {p[len(prefix):]: d for p, d in dates.items() if p.startswith(prefix)}


def page_dates(dates, rel):
    """The dates of a built page: from its own HTML, or the Markdown Retype built it from."""
    stem = re.sub(r"(^|/)index\.html$", "", rel)
    for source in (rel, os.path.join(stem, "index.md"), stem + ".md"):
        if source in dates:
            return dates[source]
    return None


def seo(site, host, langs, src=None):
    """For a built site: every page names its translations (hreflang), and one sitemap lists every page in
    every language, so search engines find each language and show the reader's own. With src, each URL also
    says when its English source last changed."""
    dates = git_dates(src) if src else {}
    lang_dir = re.compile(rf"^({'|'.join(LANGS)})(/|$)")
    pages = []
    for d, _, fs in os.walk(site):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), site)
            if not f.endswith(".html") or lang_dir.match(rel) or f == "404.html":
                continue
            text = open(os.path.join(site, rel), encoding="utf-8").read()
            if re.search(r'<meta[^>]+name="robots"[^>]+noindex', text) or re.search(r'http-equiv="refresh"', text):
                continue
            pages.append(rel)
    entries = []
    for rel in sorted(pages):
        alts = {"en": f"https://{host}{pretty(rel)}"}
        for l in langs:
            if os.path.exists(os.path.join(site, l, rel)):
                alts[l] = f"https://{host}/{l}{pretty(rel)}"
        links = "".join(f'<link rel="alternate" hreflang="{l}" href="{u}">' for l, u in alts.items())
        links += f'<link rel="alternate" hreflang="x-default" href="{alts["en"]}">'
        for l in alts:
            path = os.path.join(site, rel) if l == "en" else os.path.join(site, l, rel)
            text = open(path, encoding="utf-8").read()
            if 'hreflang="' not in text.split("</head>", 1)[0]:
                open(path, "w", encoding="utf-8").write(text.replace("</head>", links + "</head>", 1))
        xl = "".join(f'\n    <xhtml:link rel="alternate" hreflang="{l}" href="{u}"/>' for l, u in alts.items())
        day = page_dates(dates, rel)
        mod = f"\n    <lastmod>{day[1]}</lastmod>" if day else ""
        entries += [f"  <url>\n    <loc>{u}</loc>{mod}{xl}\n  </url>" for u in alts.values()]
    with open(os.path.join(site, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
                'xmlns:xhtml="http://www.w3.org/1999/xhtml">\n' + "\n".join(entries) + "\n</urlset>\n")
    robots = os.path.join(site, "robots.txt")
    have = open(robots, encoding="utf-8").read() if os.path.exists(robots) else "User-agent: *\nAllow: /\n"
    if f"Sitemap: https://{host}/sitemap.xml" not in have:
        have = have.rstrip("\n") + f"\n\nSitemap: https://{host}/sitemap.xml\n"
    open(robots, "w", encoding="utf-8").write(have)
    print(f"sitemap: {len(pages)} pages, {len(entries)} URLs", file=sys.stderr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["md", "html", "seo"])
    ap.add_argument("--src", default=".")
    ap.add_argument("--out")
    ap.add_argument("--site", help="seo mode: the built site")
    ap.add_argument("--host", help="html mode: the site's hostname, for hreflang links")
    ap.add_argument("--langs", default=",".join(LANGS))
    a = ap.parse_args()
    langs = [l for l in a.langs.split(",") if l]
    if a.mode == "seo":
        seo(a.site, a.host, langs, a.src)
        sys.exit(0)
    if not os.environ.get("ANTHROPIC_TRANSLATE_KEY"):
        print("ANTHROPIC_TRANSLATE_KEY is not set: using cached translations only", file=sys.stderr)
    done = run_md(a.src, a.out, langs) if a.mode == "md" else run_html(a.src, a.out, langs, a.host)
    print(f"review: ${SPENT.usd:.2f} spent ({REVIEW_MODEL or 'off'}, budget ${REVIEW_BUDGET:.2f} for older translations)", file=sys.stderr)
    errors = {t.api_error for t in done if t.api_error}
    if errors:
        print("The Claude API failed:", "; ".join(errors), file=sys.stderr)
    sys.exit(4 if errors else 3 if any(t.failed for t in done) else 0)
