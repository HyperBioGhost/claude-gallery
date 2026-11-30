"""
Build assets/gallery-demo.png: the real gallery, filled with neutral sample
artifacts, photographed inside a drawn Chrome window.

    python tools/readme-demo/build.py

Runs a throwaway gallery on a free port against a temp folder (nothing of
yours is read), files the samples into collections, pins two, lets the page
capture its own thumbnails, then screenshots it. The address bar shows
localhost:7477, the address people will see. Needs Playwright and Chromium,
and the internet for the page's libraries (thumbnails use html-to-image).
"""
import importlib.util
import json
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / 'src'
OUT = REPO / 'assets' / 'gallery-demo.png'
HERE = Path(__file__).resolve().parent

WIDTH, HEIGHT, SCALE = 1280, 1040, 1.5      # the page inside the window, CSS px

# ── Sample artifacts ──────────────────────────────────────────────────

PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}} body{{font-family:'Segoe UI',Inter,system-ui,sans-serif;{body}}}
{css}</style></head><body>{html}</body></html>"""

SAMPLES = {
    'campaign-dashboard.html': PAGE.format(
        body='background:#f6f7f9;color:#1d2433;padding:34px 40px',
        css='h1{font-size:30px;font-weight:650}.sub{color:#6b7385;font-size:16px;margin:6px 0 24px}'
            '.k{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}.t{background:#fff;border-radius:12px;padding:18px;box-shadow:0 1px 3px #0001}'
            '.t b{display:block;font-size:30px;margin-top:6px}.t span{color:#6b7385;font-size:14px}.up{color:#16a34a;font-size:14px}'
            '.c{display:flex;align-items:flex-end;gap:12px;height:150px;margin-top:22px;background:#fff;border-radius:12px;padding:18px}'
            '.c i{flex:1;background:#4f7cff;border-radius:6px 6px 0 0}.c i:nth-child(odd){background:#9db4ff}',
        html='<h1>Campaign performance</h1><div class="sub">Week 47 · all marketplaces</div><div class="k">'
             '<div class="t"><span>Impressions</span><b>4.8M</b><span class="up">+12%</span></div>'
             '<div class="t"><span>Clicks</span><b>96K</b><span class="up">+8%</span></div>'
             '<div class="t"><span>CTR</span><b>2.0%</b><span class="up">+0.3 pt</span></div>'
             '<div class="t"><span>Sales</span><b>$1.2M</b><span class="up">+15%</span></div></div>'
             '<div class="c">' + ''.join(f'<i style="height:{h}%"></i>' for h in (40, 55, 48, 70, 62, 85, 78, 92, 74, 96)) + '</div>'),
    'holiday-launch-deck.html': PAGE.format(
        body='background:#e8572a;color:#fff8f0;padding:52px 56px',
        css='.e{font-size:15px;letter-spacing:.18em;text-transform:uppercase;opacity:.85}h1{font-size:62px;line-height:1;margin:14px 0 34px;font-family:Georgia,serif}'
            '.r{display:flex;gap:18px}.r div{flex:1;background:#fff8f0;color:#5a1f0b;border-radius:14px;padding:18px;font-size:16px}.r b{display:block;font-size:34px;color:#e8572a}',
        html='<div class="e">Q4 · launch plan</div><h1>Holiday launch,<br>three moves</h1>'
             '<div class="r"><div><b>01</b>Gift guides live by Nov 15</div><div><b>02</b>Deals week creative</div><div><b>03</b>Retargeting in December</div></div>'),
    'landing-page-draft.html': PAGE.format(
        body='background:linear-gradient(135deg,#0f766e,#14b8a6);color:#fff;padding:50px 56px',
        css='nav{display:flex;justify-content:space-between;font-size:15px;opacity:.9}h1{font-size:50px;line-height:1.05;margin:46px 0 16px;max-width:560px}'
            'p{font-size:18px;opacity:.9;max-width:520px}a{display:inline-block;margin-top:26px;background:#fff;color:#0f766e;padding:14px 26px;border-radius:999px;font-weight:650;text-decoration:none}'
            '.m{position:absolute;right:56px;top:120px;width:230px;height:220px;border-radius:20px;background:#ffffff33;border:2px solid #ffffff66}',
        html='<nav><b>Northwind</b><span>Products · Pricing · Support</span></nav><div class="m"></div>'
             '<h1>Everything for the season, in one cart</h1><p>Fast delivery on thousands of gifts, wrapped and ready.</p><a href="#">Shop the guide</a>'),
    'welcome-email.html': PAGE.format(
        body='background:#eef1f5;padding:36px',
        css='.m{max-width:560px;margin:auto;background:#fff;border-radius:14px;overflow:hidden;box-shadow:0 2px 8px #0002}'
            '.h{background:#6d28d9;color:#fff;padding:26px 30px;font-size:26px;font-weight:650}.b{padding:24px 30px;color:#374151;font-size:16px;line-height:1.6}'
            '.b a{display:inline-block;margin-top:16px;background:#6d28d9;color:#fff;padding:11px 20px;border-radius:8px;text-decoration:none}',
        html='<div class="m"><div class="h">Welcome aboard</div><div class="b">Your store is set up. Here are three things to do in your first week, '
             'starting with your first campaign.<br><a href="#">Start your first campaign</a></div></div>'),
    'brand-palette.html': PAGE.format(
        body='background:#fbfaf7;padding:34px 40px;color:#222',
        css='h1{font-size:26px;margin-bottom:18px;font-family:Georgia,serif;font-weight:400}.g{display:grid;grid-template-columns:repeat(5,1fr);gap:14px}'
            '.s{height:150px;border-radius:12px;display:flex;align-items:flex-end;padding:10px;font:13px Consolas,monospace;color:#fff}',
        html='<h1>Brand palette</h1><div class="g">' + ''.join(
            f'<div class="s" style="background:{c}">{c}</div>' for c in ('#1f3a5f', '#e8572a', '#f2c14e', '#4c9f70', '#8e6c8a')) + '</div>'),
    'logo-concepts.svg': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 340"><rect width="600" height="340" fill="#fbfaf7"/>'
        '<circle cx="120" cy="170" r="70" fill="#1f3a5f"/><rect x="95" y="145" width="50" height="50" fill="#f2c14e"/>'
        '<rect x="240" y="100" width="120" height="140" rx="14" fill="#e8572a"/><circle cx="300" cy="170" r="34" fill="#fbfaf7"/>'
        '<rect x="420" y="160" width="130" height="20" fill="#4c9f70"/><circle cx="485" cy="120" r="30" fill="#4c9f70"/></svg>',
    'product-brief.md': '# Holiday launch brief\n\nWe lead with gift guides in the first two weeks of November, then move budget '
        'to deals-week creative. Success is a 15% lift in new-to-brand sales against last year.\n\n## Audience\n\n- Gift shoppers\n',
    'meeting-notes.md': '# Weekly sync, 24 November\n\nCreative for deals week is approved. Landing page copy needs one more pass '
        'before Friday, and the email goes to review on Monday.\n',
    'campaign-config.json': json.dumps({'campaign': 'holiday-2026', 'markets': ['US', 'UK', 'DE'],
        'budget': {'daily': 1500, 'currency': 'USD'}, 'creatives': [{'id': 'gift-guide', 'format': 'video'}]}),
    'weekly-results.csv': 'Week,Impressions,Clicks,Sales\n44,3.9M,78K,$0.91M\n45,4.2M,84K,$1.02M\n46,4.5M,90K,$1.10M\n47,4.8M,96K,$1.21M\n',
    'resize_images.py': '"""Resize campaign images for each placement."""\nfrom pathlib import Path\n\nSIZES = {"banner": (1200, 628), "square": (1080, 1080)}\n\n'
        'def resize_all(folder):\n    for path in Path(folder).glob("*.png"):\n        print("resizing", path.name)\n',
    'ad-schedule.yaml': 'campaign: holiday-2026\nflights:\n  - name: gift guides\n    start: 2026-11-01\n    end: 2026-11-20\n  - name: deals week\n    start: 2026-11-21\n',
}
COLLECTIONS = [
    ('Holiday launch', 'orange', 'stripes', ['holiday-launch-deck.html', 'landing-page-draft.html', 'welcome-email.html', 'product-brief.md']),
    ('Brand kit', 'violet', 'dots', ['brand-palette.html', 'logo-concepts.svg']),
]
# Newest last: the gallery lists the most recently added first.
ORDER = ['ad-schedule.yaml', 'resize_images.py', 'brand-palette.html', 'logo-concepts.svg', 'welcome-email.html',
         'landing-page-draft.html', 'holiday-launch-deck.html', 'product-brief.md', 'meeting-notes.md',
         'campaign-config.json', 'weekly-results.csv', 'teaser-cut.webm', 'campaign-dashboard.html']


def serve(root):
    spec = importlib.util.spec_from_file_location('gallery_server', SRC / 'server.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for k, v in dict(ROOT=root, THUMBNAIL_DIR=root / '.card-thumbnails', HISTORY_DIR=root / '.history',
                     UNSAVED_DIR=root / '.unsaved', INDEX_FILE=root / 'artifacts.json',
                     COLLECTIONS_FILE=root / 'collections.json', LOG_FILE=root / 'gallery.log',
                     GALLERY_HTML=SRC / 'gallery.html').items():
        setattr(mod, k, v)
    mod.setup_logging()
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    srv = mod.http.server.ThreadingHTTPServer(('127.0.0.1', port), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f'http://127.0.0.1:{port}'


def post(base, path, body):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {'Content-Type': 'application/json'}, method='POST')
    return json.loads(urllib.request.urlopen(req).read())


TEASER = PAGE.format(
    body='background:#1f3a5f;color:#fff8f0;overflow:hidden;height:100vh;display:grid;place-items:center',
    css='h1{font:64px Georgia,serif;position:relative;z-index:1}.d{position:absolute;border-radius:50%;animation:m 2.5s linear infinite}'
        '@keyframes m{to{transform:translateX(180px)}}',
    html='<div class="d" style="width:260px;height:260px;background:#e8572a;left:8%;top:18%"></div>'
         '<div class="d" style="width:150px;height:150px;background:#f2c14e;left:58%;top:52%"></div>'
         '<h1>Gift guide 2026</h1>')


def record_teaser(pw, dest):
    """A short real clip, recorded from an animated page, for the video card."""
    with tempfile.TemporaryDirectory() as tmp:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={'width': 640, 'height': 360},
                                  record_video_dir=tmp, record_video_size={'width': 640, 'height': 360})
        page = ctx.new_page()
        page.set_content(TEASER)
        page.wait_for_timeout(2500)
        video = page.video.path()
        ctx.close()
        browser.close()
        shutil.copy2(video, dest)


def main():
    root = Path(tempfile.mkdtemp()) / 'artifacts'
    root.mkdir()
    for name, text in SAMPLES.items():
        (root / name).write_text(text, encoding='utf-8')
    with sync_playwright() as pw:
        record_teaser(pw, root / 'teaser-cut.webm')
    srv, base = serve(root)
    for name in ORDER:
        urllib.request.urlopen(base + '/notify?file=' + urllib.parse.quote(name)).read()
    ids = {}
    for name, color, pattern, members in COLLECTIONS:
        made = post(base, '/collections/create', {'name': name, 'color': color, 'pattern': pattern, 'artifacts': members})
        ids[name] = next(c['id'] for c in made['collections'] if c['name'] == name)
    post(base, '/collections/pin', {'collections': [ids['Holiday launch']], 'artifacts': ['campaign-dashboard.html']})

    shot = HERE / '_gallery.png'
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={'width': WIDTH, 'height': HEIGHT}, device_scale_factor=SCALE)
        page.goto(base, wait_until='networkidle')
        # Let the page capture its own pictures, then reload so the grid and
        # the collection covers show them.
        page.wait_for_timeout(1500)
        page.wait_for_function('() => thumbnailQueue.length === 0 && !thumbnailCapturing', timeout=90000)
        page.reload(wait_until='networkidle')
        page.wait_for_timeout(1500)
        page.wait_for_function('() => thumbnailQueue.length === 0 && !thumbnailCapturing', timeout=90000)
        page.reload(wait_until='networkidle')
        page.wait_for_function("() => document.querySelectorAll('[data-excerpt=ready]').length >= 3", timeout=20000)
        page.mouse.move(2, 2)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(shot))

        frame = browser.new_page(viewport={'width': WIDTH + 80, 'height': HEIGHT + 140}, device_scale_factor=SCALE)
        frame.goto((HERE / 'frame.html').as_uri() + '?shot=' + urllib.parse.quote(shot.as_uri()))
        frame.wait_for_function("() => document.getElementById('shot').complete")
        frame.locator('#stage').screenshot(path=str(OUT))
        browser.close()
    srv.shutdown()
    shot.unlink()
    print('wrote', OUT.relative_to(REPO), OUT.stat().st_size // 1024, 'KB')


if __name__ == '__main__':
    sys.exit(main())
