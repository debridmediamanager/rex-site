"""Check what every page tells search engines, AI crawlers and link previews about itself.

/android and /download were shared as a bare title for months: no image, no URL, no card.

  python3 tests/metadata.py [public or dist]
"""
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
import json
import re
import struct
import sys

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'public'
HOST = re.search(r'--host (\S+)', (ROOT / 'deploy.sh').read_text())[1].rstrip('|')
ONCE = ('description', 'og:title', 'og:description', 'og:type', 'og:url', 'og:site_name', 'og:locale', 'og:image',
        'og:image:width', 'og:image:height', 'og:image:alt', 'twitter:card', 'twitter:title', 'twitter:description',
        'twitter:image', 'twitter:image:alt')
COPY = ('title', 'description', 'og:title', 'og:description', 'og:image:alt', 'twitter:title', 'twitter:description', 'twitter:image:alt')


class Head(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.meta, self.canonical, self.types, self.crumbs, self.inside = defaultdict(list), [], [], [], ''
        self.feed(text.split('</head>', 1)[0])

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == 'meta' and (d.get('name') or d.get('property')):
            self.meta[d.get('name') or d['property']].append(d.get('content', ''))
        if tag == 'link' and d.get('rel') == 'canonical':
            self.canonical.append(d['href'])
        self.inside = 'ld' if d.get('type') == 'application/ld+json' else tag

    def handle_endtag(self, tag):
        self.inside = ''

    def handle_data(self, data):
        if self.inside == 'title':
            self.meta['title'].append(data)
        if self.inside == 'ld':
            data = json.loads(data)
            nodes = data if isinstance(data, list) else data.get('@graph', [data])
            self.types += [n['@type'] for n in nodes]
            self.crumbs += [c['item'] for n in nodes for c in n.get('itemListElement', [])]


errors, titles, checked = [], {}, 0
for file in sorted(PUBLIC.rglob('*.html')):
    page = file.relative_to(PUBLIC).as_posix()
    if page.endswith('404.html'):
        continue
    head = Head(file.read_text(encoding='utf-8'))
    m = head.meta
    bad = [k for k in ('title', *ONCE) if len(m[k]) != 1 or not m[k][0]]
    if bad:
        errors.append(f'{page}: needs exactly one {", ".join(bad)}')
        continue
    url = f'https://{HOST}/' + re.sub(r'\.html$', '', re.sub(r'(^|/)index\.html$', r'\1', page))
    if head.canonical != [url] or m['og:url'] != [url]:
        errors.append(f'{page}: canonical {head.canonical} and og:url {m["og:url"]} should be {url}')
    image = m['og:image'][0].split('?')[0]
    card = PUBLIC / image.removeprefix(f'https://{HOST}/')
    if m['twitter:image'] != m['og:image'] or not card.is_file() or struct.unpack('>II', card.read_bytes()[16:24]) != (1200, 630):
        errors.append(f'{page}: {image} is not a 1200x630 card of this site')
    if not head.types:
        errors.append(f'{page}: no structured data')
    if head.crumbs and head.crumbs[-1] != url:
        errors.append(f'{page}: breadcrumbs lead to {head.crumbs[-1]}')
    checked += 1
    if m['og:locale'][0] == 'en_US':  # a page not translated yet repeats the English one
        if titles.setdefault(m['title'][0], page) != page:
            errors.append(f'{page}: same title as {titles[m["title"][0]]}')
        errors += [f'{page}: {k} uses a comma or colon or dash' for k in COPY if re.search(r'[,:—]', m[k][0])]
listing = PUBLIC / 'llms.txt'
if not listing.is_file():
    errors.append('llms.txt is missing')
else:
    text = listing.read_text(encoding='utf-8')
    own = re.findall(rf'\(https://{re.escape(HOST)}/([^)]*)\)', text)
    errors += [f'llms.txt: {p} is not a page' for p in own if not any(
        (PUBLIC / c).is_file() for c in (p, p + '.html', p + 'index.html'))]
    if not text.startswith('# ') or '\n> ' not in text:
        errors.append('llms.txt: needs a heading and a summary')
if errors:
    sys.exit('\n'.join(errors))
print(f'{checked} pages checked on {HOST}')
