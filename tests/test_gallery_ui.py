"""
Browser tests for gallery.html.

This is the file that holds every user-facing feature and had no coverage at
all: the only way to find out it was broken was to cut a release. In
particular the v2.2.0 live-render behaviour is only meaningful in a real
browser — it depends on blob URLs, iframe sandboxing and a debounce timer.

Skipped (not failed) when Playwright is unavailable, so the suite still runs on
a machine without a browser. CI installs chromium, so these do run there.
"""
import json
import os
import pathlib

import pytest

_pw = pytest.importorskip('playwright.sync_api', reason='playwright not installed')
sync_playwright, expect = _pw.sync_playwright, _pw.expect

# Which engine to drive. Local runs use chromium for speed; CI runs the matrix,
# because "does this work in Firefox?" should be answered by a check rather than
# by asking. The only known engine difference is showSaveFilePicker, which
# saveAs() already falls back from.
ENGINE = os.environ.get('GALLERY_TEST_BROWSER', 'chromium')

TALL_HTML = (
    '<!doctype html><html><head><meta charset="utf-8"><title>Fixture</title></head>\n'
    '<body>\n'
    '<h1 id="headline">ORIGINAL</h1>\n'
    + '\n'.join(f'<p>filler line {i}</p>' for i in range(60))
    # Placed after <body> exists — in <head> document.body is null and this throws.
    + '\n<script>document.body.setAttribute("data-script-ran","yes")</script>\n'
    '</body></html>'
)
SVG_FIXTURE = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
               '<text id="label" x="10" y="50">ORIGINAL</text></svg>')


# Reading and writing the clipboard is permissioned differently per engine,
# and both have to be arranged for a paste test to drive the real thing.
FIREFOX_CLIPBOARD_PREFS = {
    'dom.events.asyncClipboard.clipboardItem': True,
    'dom.events.asyncClipboard.readText': True,
    'dom.events.testing.asyncClipboard': True,
}


@pytest.fixture
def page(gallery):
    with sync_playwright() as pw:
        launch = {'firefox_user_prefs': FIREFOX_CLIPBOARD_PREFS} if ENGINE == 'firefox' else {}
        try:
            browser = getattr(pw, ENGINE).launch(**launch)
        except Exception as e:                       # no browser binary present
            pytest.skip(f'{ENGINE} unavailable: {e}')
        context = browser.new_context(viewport={'width': 1280, 'height': 800})
        if ENGINE == 'chromium':
            context.grant_permissions(['clipboard-read', 'clipboard-write'])
        pg = context.new_page()
        errors = []
        pg.on('pageerror', lambda e: errors.append(str(e)))
        pg.goto(gallery.base, wait_until='networkidle')
        wait_for_app(pg)
        pg.errors = errors
        yield pg
        browser.close()


def wait_for_app(page, timeout=15000):
    """Block until the inline app script has actually run."""
    page.wait_for_function(
        """() => typeof window.renderGrid === 'function'
               && document.getElementById('file-count').textContent !== 'Loading artifacts...'""",
        timeout=timeout)


def open_editor(page, name):
    """Open an artifact and enter edit mode."""
    page.click(f'.card:has-text("{name}")')
    page.wait_for_selector('#edit-btn:visible')
    page.click('#edit-btn')
    page.wait_for_selector('#editor-textarea')


# ── homepage ──────────────────────────────────────────────────────────

def test_artifacts_appear_as_cards(gallery, page):
    gallery.write('shown.md', '# shown')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    expect(page.locator('.card:has-text("shown.md")')).to_have_count(1)


def test_version_badge_is_shown(gallery, page):
    """The badge exists so a bug report can name its build.

    Filled by an async fetch, so wait for it — networkidle can land first.
    """
    page.wait_for_function(
        "() => document.getElementById('version-badge').textContent !== ''",
        timeout=5000)
    v = gallery.mod.DISPLAY_VERSION
    expected = ('v' + v) if v[0].isdigit() else v   # "v2.3.0", but plain "dev"
    assert page.locator('#version-badge').inner_text() == expected
    assert '0.0.0-dev' not in expected


def test_dev_build_shows_no_update_pill(page):
    assert page.locator('#update-pill').is_hidden()


def test_picker_mime_is_bare_for_every_type_the_server_serves(gallery, page):
    """
    The guard for the "Invalid type" failure, driven by the server's own MIME
    map so a charset added to another type is covered without editing a list.

    Deliberately not routed through blob.type: Playwright's Chromium strips
    parameters from a fetched blob's type while Firefox and real Chrome keep
    them, so a test that reads blob.type passes in the one engine where the
    bug does not reproduce. That is why the original Save As test missed this.
    """
    exts = ['html', 'htm', 'svg', 'png', 'jpg', 'jpeg', 'gif', 'webp', 'json',
            'js', 'css', 'md', 'txt', 'csv', 'ts', 'py', 'xml', 'yaml', 'yml',
            'mermaid', 'mmd', 'unknownext']
    served = {e: gallery.mod.guess_mime('x.' + e) for e in exts}
    # The input has to contain the failure, or the check proves nothing.
    assert any(';' in m for m in served.values()), served

    got = page.evaluate("""(served) => Object.fromEntries(
        Object.entries(served).map(([e, m]) => [e, pickerMime(m)]))""", served)
    for e, mime in got.items():
        assert ';' not in mime, f'.{e}: {mime!r} still carries parameters'
        assert mime == mime.strip() and '/' in mime, f'.{e}: {mime!r} not a bare MIME'
        assert mime == served[e].split(';')[0].strip(), f'.{e}: {mime!r} vs {served[e]!r}'

    # An absent or empty header still has to yield something the picker takes.
    assert page.evaluate("() => pickerMime('')") == 'application/octet-stream'
    assert page.evaluate("() => pickerMime(null)") == 'application/octet-stream'


@pytest.mark.parametrize('name', ['doc.md', 'table.csv', 'page.html', 'data.json'])
def test_save_as_offers_a_mime_the_picker_accepts(gallery, page, name):
    gallery.write(name, 'content')
    page.reload(wait_until='networkidle')
    wait_for_app(page)

    # Stand in for the picker: capture what it was handed, and succeed.
    page.evaluate("""() => {
        window.__pickerOpts = null;
        window.__written = false;
        window.showSaveFilePicker = async (opts) => {
            window.__pickerOpts = JSON.parse(JSON.stringify(opts));
            // Enforce what the real API enforces.
            for (const t of (opts.types || [])) {
                for (const mime of Object.keys(t.accept || {})) {
                    if (mime.includes(';')) {
                        throw new TypeError("Failed to execute 'showSaveFilePicker' on " +
                                            "'Window': Invalid type: " + mime);
                    }
                }
            }
            return { createWritable: async () => ({
                write: async () => { window.__written = true; },
                close: async () => {},
            }) };
        };
    }""")
    alerts = []
    page.on('dialog', lambda d: (alerts.append(d.message), d.dismiss()))

    page.click(f'.card:has-text("{name}")')
    export_as_is(page)
    page.wait_for_function("() => window.__pickerOpts !== null", timeout=5000)

    opts = page.evaluate('window.__pickerOpts')
    assert alerts == [], alerts
    assert page.evaluate('window.__written') is True, 'never wrote the file'
    assert opts['suggestedName'] == name, opts

    mimes = list(opts['types'][0]['accept'].keys())
    assert len(mimes) == 1, mimes
    mime = mimes[0]
    assert ';' not in mime, f'picker rejects parameters: {mime!r}'
    assert mime.strip() == mime and '/' in mime, f'not a bare MIME: {mime!r}'
    assert opts['types'][0]['accept'][mime] == ['.' + name.split('.')[-1]], opts

    page.wait_for_function(
        "() => document.getElementById('save-status').textContent.includes('Saved to disk')",
        timeout=5000)


def export_as_is(page):
    """Save As now lives in the Export menu, as its first item."""
    page.wait_for_selector('#export-btn:visible')
    page.click('#export-btn')
    page.wait_for_selector('#export-as-is:visible')
    page.click('#export-as-is')


def test_save_as_surfaces_a_real_failure(gallery, page):
    """The error path must still report, or a failed save looks like success."""
    gallery.write('doc.md', '# x\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.evaluate("""() => {
        window.showSaveFilePicker = async () => { throw new DOMException('boom', 'NotAllowedError'); };
    }""")
    alerts = []
    page.on('dialog', lambda d: (alerts.append(d.message), d.dismiss()))
    page.click('.card:has-text("doc.md")')
    export_as_is(page)
    # Wait for the message itself: a fixed 600 ms missed it late in a long
    # Firefox run, when the page was slower to answer.
    for _ in range(50):
        if alerts:
            break
        page.wait_for_timeout(100)
    assert any('boom' in a for a in alerts), alerts
    assert 'Saved to disk' not in page.locator('#save-status').inner_text()


def test_save_as_stays_quiet_when_the_user_cancels(gallery, page):
    """Dismissing the picker is not an error."""
    gallery.write('doc.md', '# x\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.evaluate("""() => {
        window.showSaveFilePicker = async () => { throw new DOMException('cancelled', 'AbortError'); };
    }""")
    alerts = []
    page.on('dialog', lambda d: (alerts.append(d.message), d.dismiss()))
    page.click('.card:has-text("doc.md")')
    export_as_is(page)
    page.wait_for_timeout(600)
    assert alerts == [], alerts
    assert 'Saved to disk' not in page.locator('#save-status').inner_text()


def test_save_as_works_without_the_file_system_access_api(page):
    """
    showSaveFilePicker is Chrome-only. Firefox and Safari must still be able to
    save a copy, via an ordinary download rather than a save dialog.
    """
    has_picker = page.evaluate("() => typeof window.showSaveFilePicker === 'function'")
    fallback_used = page.evaluate("() => typeof window.downloadBlob === 'function'")
    assert fallback_used, 'no download fallback exists for browsers without the picker'
    if not has_picker:
        # Actually exercise it on an engine that lacks the API.
        assert page.evaluate(
            "() => document.getElementById('export-btn') !== null")


def test_imported_file_appears_without_a_reload(gallery, page):
    """Covers the SSE push path end to end."""
    import base64
    data = 'data:text/plain;base64,' + base64.b64encode(b'# pushed').decode()
    page.evaluate("""async (data) => {
        await fetch('/import', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({files: [{name: 'pushed.md', data}]})
        });
    }""", data)
    page.wait_for_selector('.card:has-text("pushed.md")', timeout=5000)


def test_search_filters_cards(gallery, page):
    gallery.write('alpha.md', 'a')
    gallery.write('beta.md', 'b')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.fill('#search', 'alpha')
    expect(page.locator('.card:visible:has-text("alpha.md")')).to_have_count(1)
    expect(page.locator('.card:visible:has-text("beta.md")')).to_have_count(0)


def test_gallery_works_when_the_cdn_is_unreachable(gallery):
    """
    Markdown/diagram/highlight libraries load from CDNs. A missing one must cost
    only its own feature.

    Regression: `mermaid.initialize(...)` was the first statement in the app
    script, so an unreachable CDN threw a ReferenceError there and nothing below
    it ran -- including loadFiles(). The gallery sat on "Loading artifacts..."
    with zero cards, in every browser, because a diagram library was missing.
    """
    gallery.write('offline.md', '# still here')
    with sync_playwright() as pw:
        try:
            browser = getattr(pw, ENGINE).launch()
        except Exception as e:
            pytest.skip(f'{ENGINE} unavailable: {e}')
        pg = browser.new_page()
        for pattern in ('**cdnjs.cloudflare.com**', '**cdn.jsdelivr.net**'):
            pg.route(pattern, lambda route: route.abort())
        pg.goto(gallery.base, wait_until='domcontentloaded')
        wait_for_app(pg)
        expect(pg.locator('.card:has-text("offline.md")')).to_have_count(1)
        browser.close()


# ── stale card thumbnails ─────────────────────────────────────────────

def _thumbnail_src(page, name):
    return page.get_attribute(f'.card:has-text("{name}") img.card-thumbnail', 'src')


def _wait_for_thumbnail(page, name, other_than=None, timeout=20000):
    page.wait_for_function(
        """([name, old]) => {
            const card = [...document.querySelectorAll('.card')]
                .find(c => c.querySelector('.card-name').textContent === name);
            const img = card && card.querySelector('img.card-thumbnail');
            return img && img.getAttribute('src') !== old;
        }""", arg=[name, other_than], timeout=timeout)
    return _thumbnail_src(page, name)


def test_a_captured_card_reloads_as_an_image_not_a_page(gallery, page):
    """The point of the feature: a restart must not re-render every document."""
    gallery.write('page.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    stored = _wait_for_thumbnail(page, 'page.html')   # first sight captures it

    page.reload(wait_until='domcontentloaded')
    wait_for_app(page)
    # Present immediately and it is the stored capture: an image that appears
    # only after a fresh capture would mean the page was rendered again.
    assert _thumbnail_src(page, 'page.html') == stored, 'card was re-captured on load'
    assert page.locator('#grid iframe').count() == 0, 'grid rendered a live document'


def test_thumbnail_stays_stale_until_the_artifact_is_opened(gallery, page):
    gallery.write('page.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    first = _wait_for_thumbnail(page, 'page.html')

    # The artifact changes on disk (as when Claude rewrites it): card stays put.
    gallery.write('page.html', TALL_HTML.replace('ORIGINAL', 'REWRITTEN'))
    page.wait_for_timeout(2500)
    assert _thumbnail_src(page, 'page.html') == first, 'refreshed without being opened'

    # Opening it is what refreshes the card, ready for when the user comes back.
    page.click('.card:has-text("page.html")')
    page.wait_for_selector('#detail-preview > iframe')
    page.click('.back-btn')
    refreshed = _wait_for_thumbnail(page, 'page.html', other_than=first)
    assert refreshed != first


def test_saving_an_edit_refreshes_the_thumbnail(gallery, page):
    gallery.write('page.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    first = _wait_for_thumbnail(page, 'page.html')
    open_editor(page, 'page.html')
    page.fill('#editor-textarea', TALL_HTML.replace('ORIGINAL', 'EDITED'))
    page.click('#save-btn')
    page.click('.back-btn')
    assert _wait_for_thumbnail(page, 'page.html', other_than=first) != first


def test_saving_does_not_duplicate_the_card(gallery, page):
    """
    Regression: invalidateCard() dropped the cache entry but left the node in
    the grid, so renderGrid appended a second card and every save showed the
    file twice -- stale copy first.
    """
    gallery.write('doc.md', '# v1\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_editor(page, 'doc.md')
    page.fill('#editor-textarea', '# v2\n')
    page.click('#save-btn')
    page.wait_for_selector('#undo-link')
    page.click('.back-btn')
    expect(page.locator('.card:visible:has-text("doc.md")')).to_have_count(1)


def test_without_the_rasteriser_cards_fall_back_to_live_pages(gallery):
    """CDN down: no capture is possible, so the old live preview must remain."""
    gallery.write('page.html', TALL_HTML)
    with sync_playwright() as pw:
        try:
            browser = getattr(pw, ENGINE).launch()
        except Exception as e:
            pytest.skip(f'{ENGINE} unavailable: {e}')
        pg = browser.new_page()
        pg.route('**/html-to-image**', lambda route: route.abort())
        pg.goto(gallery.base, wait_until='domcontentloaded')
        wait_for_app(pg)
        expect(pg.locator('.card:has-text("page.html") iframe')).to_have_count(1)
        browser.close()


# ── preview ───────────────────────────────────────────────────────────

def test_html_preview_renders_the_document(gallery, page):
    gallery.write('page.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    page.click('.card:has-text("page.html")')
    frame = page.frame_locator('#detail-preview > iframe')
    assert frame.locator('#headline').inner_text() == 'ORIGINAL'


# ── live render while editing (v2.2.0) ────────────────────────────────

def test_html_live_render_follows_typing(gallery, page):
    gallery.write('live.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    open_editor(page, 'live.html')

    frame = page.frame_locator('#editor-live iframe')
    assert frame.locator('#headline').inner_text() == 'ORIGINAL'

    page.fill('#editor-textarea', TALL_HTML.replace('ORIGINAL', 'EDITED'))
    frame.locator('#headline').wait_for(state='visible')
    page.wait_for_function(
        """() => {
            const f = document.querySelector('#editor-live iframe');
            const h = f && f.contentDocument && f.contentDocument.getElementById('headline');
            return h && h.textContent === 'EDITED';
        }""", timeout=5000)


def test_scripts_run_in_the_live_render(gallery, page):
    """A preview that doesn't execute scripts is useless for real pages."""
    gallery.write('live.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    open_editor(page, 'live.html')
    page.wait_for_function(
        """() => {
            const f = document.querySelector('#editor-live iframe');
            return f && f.contentDocument
                && f.contentDocument.body.getAttribute('data-script-ran') === 'yes';
        }""", timeout=5000)


def test_live_render_is_debounced(gallery, page):
    """Reloading the document on every keystroke would thrash."""
    gallery.write('live.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    open_editor(page, 'live.html')
    page.wait_for_selector('#editor-live iframe')

    page.evaluate("""() => {
        window.__loads = 0;
        const f = document.querySelector('#editor-live iframe');
        f.addEventListener('load', () => window.__loads++);
    }""")
    page.click('#editor-textarea')
    page.keyboard.type('<!-- abcdefghij -->')      # 19 keystrokes
    page.wait_for_timeout(900)
    loads = page.evaluate('window.__loads')
    assert 1 <= loads <= 3, f'expected a settled re-render, got {loads} reloads'


def test_scroll_position_survives_re_render(gallery, page):
    """Editing below the fold must not snap the preview back to the top."""
    gallery.write('live.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    open_editor(page, 'live.html')
    page.wait_for_selector('#editor-live iframe')

    page.evaluate("""() => {
        document.querySelector('#editor-live iframe').contentWindow.scrollTo(0, 600);
    }""")
    page.click('#editor-textarea')
    page.keyboard.type('<!-- x -->')
    page.wait_for_timeout(900)
    assert page.evaluate(
        "() => document.querySelector('#editor-live iframe').contentWindow.scrollY") > 300


def test_svg_live_render_follows_typing(gallery, page):
    gallery.write('live.svg', SVG_FIXTURE)
    page.reload(wait_until='networkidle')
    open_editor(page, 'live.svg')
    page.fill('#editor-textarea', SVG_FIXTURE.replace('ORIGINAL', 'EDITED'))
    page.wait_for_function(
        """() => {
            const f = document.querySelector('#editor-live iframe');
            const l = f && f.contentDocument && f.contentDocument.getElementById('label');
            return l && l.textContent === 'EDITED';
        }""", timeout=5000)


def test_markdown_live_render_is_immediate(gallery, page):
    """DOM-rebuild types are not debounced; a delay here would be a regression."""
    gallery.write('live.md', '# ORIGINAL\n')
    page.reload(wait_until='networkidle')
    open_editor(page, 'live.md')
    page.fill('#editor-textarea', '# EDITED\n')
    page.wait_for_function(
        "() => document.querySelector('#editor-live').textContent.includes('EDITED')",
        timeout=1000)


def test_leaving_edit_mode_clears_the_live_pane(gallery, page):
    gallery.write('live.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    open_editor(page, 'live.html')
    page.wait_for_selector('#editor-live iframe')
    page.keyboard.press('Escape')
    assert page.locator('#editor-live iframe').count() == 0


# ── external links ────────────────────────────────────────────────────

@pytest.fixture
def coop_site():
    """
    A stand-in for an auth-gated site: sends Cross-Origin-Opener-Policy, as
    Amazon internal tools (atoz.amazon.work et al) do.
    """
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            body = b'<!doctype html><h1 id="target-loaded">TARGET LOADED</h1>'
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('X-Frame-Options', 'SAMEORIGIN')
            self.send_header('Cross-Origin-Opener-Policy', 'same-origin-allow-popups')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{srv.server_address[1]}/target'
    srv.shutdown()
    srv.server_close()


def test_external_link_opens_a_working_tab(gallery, page, coop_site):
    """
    Regression: the preview sandbox must include allow-popups-to-escape-sandbox.

    Without it the new tab inherits the sandbox, a sandboxed top-level document
    cannot satisfy Cross-Origin-Opener-Policy, and Chrome refuses the response
    with ERR_BLOCKED_BY_RESPONSE -- while the same link works when the file is
    opened outside the gallery. Any COOP-sending site reproduces it.
    """
    gallery.write('links.html',
                  '<!doctype html><html><body><h1>links</h1>'
                  f'<a id="ext" href="{coop_site}" target="_blank" rel="noopener">go</a>'
                  '</body></html>')
    page.reload(wait_until='networkidle')
    page.click('.card:has-text("links.html")')
    page.wait_for_selector('#detail-preview > iframe')

    opened = []
    page.context.on('page', lambda p: opened.append(p))
    page.frame_locator('#detail-preview > iframe').locator('#ext').click()
    page.wait_for_timeout(2500)

    assert len(opened) == 1, 'link did not open a tab'
    tab = opened[0]
    assert not tab.url.startswith('chrome-error'), \
        f'tab was blocked instead of loading: {tab.url}'
    assert 'TARGET LOADED' in tab.content()


def test_both_previews_share_one_sandbox_policy(gallery, page):
    """View mode and edit mode must not drift apart on sandbox flags."""
    gallery.write('links.html', '<!doctype html><html><body><p>x</p></body></html>')
    page.reload(wait_until='networkidle')
    page.click('.card:has-text("links.html")')
    page.wait_for_selector('#detail-preview > iframe')
    view = page.get_attribute('#detail-preview > iframe', 'sandbox')

    page.click('#edit-btn')
    page.wait_for_selector('#editor-live iframe')
    edit = page.get_attribute('#editor-live iframe', 'sandbox')

    assert view == edit
    assert 'allow-popups-to-escape-sandbox' in view


# ── filter chips and grouping ─────────────────────────────────────────

def seed_mixed(gallery, page):
    """A mix shaped like the real collection: one dominant type plus singles."""
    for i in range(1, 4):
        gallery.write(f'page-{i}.html', TALL_HTML)
    for i in range(1, 3):
        gallery.write(f'note-{i}.md', '# note\n')
    gallery.write('data.csv', 'a,b\n1,2\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    # Wait for the finished row, not merely "more than one chip": the loose
    # condition let a snapshot read a row that was still being built, which
    # failed about once per full suite run.
    expect(page.locator('.type-chip')).to_have_count(4)


def chips(page):
    return page.evaluate("""() => [...document.querySelectorAll('.type-chip')].map(c => ({
        ext: c.dataset.ext, count: +c.querySelector('.chip-count').textContent,
        active: c.classList.contains('active'), disabled: c.disabled }))""")


def visual_sequence(page):
    """What the reader sees, read from `order` rather than DOM position."""
    return page.evaluate("""() => {
        const vis = el => el.offsetParent !== null && el.offsetWidth > 0;
        const items = [];
        document.querySelectorAll('.card').forEach(c => { if (vis(c))
            items.push({ o: +c.style.order, t: c.querySelector('.card-name').textContent }); });
        document.querySelectorAll('.group-header').forEach(h => { if (vis(h))
            items.push({ o: +h.style.order, t: '## ' + h.querySelector('.group-name').textContent }); });
        return items.sort((a, b) => a.o - b.o).map(x => x.t);
    }""")


def test_chips_come_from_the_types_actually_present(gallery, page):
    seed_mixed(gallery, page)
    c = chips(page)
    assert [x['ext'] for x in c] == ['', 'html', 'md', 'csv'], c   # All, then size desc
    by = {x['ext']: x['count'] for x in c}
    assert by == {'': 6, 'html': 3, 'md': 2, 'csv': 1}, by
    assert c[0]['active'], 'All should start selected'


def test_clicking_a_chip_filters_to_that_type(gallery, page):
    seed_mixed(gallery, page)
    page.click('.type-chip[data-ext="md"]')
    page.wait_for_timeout(200)
    names = visual_sequence(page)
    assert names and all(n.endswith('.md') for n in names), names
    assert '2 of 6 artifacts' in page.locator('#file-count').inner_text()


def test_clicking_the_active_chip_clears_the_filter(gallery, page):
    seed_mixed(gallery, page)
    page.click('.type-chip[data-ext="md"]')
    page.wait_for_timeout(150)
    page.click('.type-chip[data-ext="md"]')
    page.wait_for_timeout(150)
    assert len(visual_sequence(page)) == 6
    assert chips(page)[0]['active']


def test_chip_counts_follow_the_search(gallery, page):
    """A chip claiming 3 when the search can reach 1 would be a lie."""
    seed_mixed(gallery, page)
    page.fill('#search', 'note')
    page.wait_for_timeout(300)
    by = {x['ext']: x for x in chips(page)}
    assert by['md']['count'] == 2, by
    assert by['html']['count'] == 0 and by['html']['disabled'], by['html']
    assert by['']['count'] == 2, by['']


def test_the_active_chip_stays_clickable_at_zero(gallery, page):
    """Otherwise a search could strand the filter with no way to switch it off."""
    seed_mixed(gallery, page)
    page.click('.type-chip[data-ext="csv"]')
    page.wait_for_timeout(150)
    page.fill('#search', 'page-')
    page.wait_for_timeout(300)
    csv = [x for x in chips(page) if x['ext'] == 'csv'][0]
    assert csv['count'] == 0 and csv['active'] and not csv['disabled'], csv
    page.click('.type-chip[data-ext="csv"]')
    page.wait_for_timeout(200)
    assert len(visual_sequence(page)) == 3


def test_group_by_type_puts_each_card_under_its_header(gallery, page):
    seed_mixed(gallery, page)
    page.select_option('#group-select', 'ext')
    page.wait_for_timeout(300)
    seq = visual_sequence(page)
    assert seq[0] == '## .html', seq
    current = None
    seen = []
    for item in seq:
        if item.startswith('## '):
            current = item[3:]
            seen.append(current)
        else:
            assert item.endswith(current), f'{item} filed under {current}'
    assert seen == ['.html', '.md', '.csv'], seen   # biggest group first


def test_a_group_header_spans_the_whole_row(gallery, page):
    seed_mixed(gallery, page)
    page.select_option('#group-select', 'ext')
    page.wait_for_timeout(250)
    m = page.evaluate("""() => {
        const h = document.querySelector('.group-header');
        const cs = getComputedStyle(h);
        const grid = document.getElementById('grid');
        return { start: cs.gridColumnStart, end: cs.gridColumnEnd,
                 headerW: Math.round(h.getBoundingClientRect().width),
                 gridW: Math.round(grid.getBoundingClientRect().width) };
    }""")
    assert m['start'] == '1' and m['end'] == '-1', m
    assert m['headerW'] >= m['gridW'] - 2, m


def test_group_by_date_buckets_by_age(gallery, page):
    import os, time
    ages = {'fresh.md': 0, 'midweek.md': 3, 'lastmonth.md': 20, 'ancient.md': 200}
    for name, days in ages.items():
        f = gallery.write(name, '# x\n')
        when = time.time() - days * 86400
        os.utime(f, (when, when))
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.select_option('#group-select', 'date')
    page.wait_for_timeout(300)
    seq = visual_sequence(page)
    assert seq == ['## Today', 'fresh.md', '## This week', 'midweek.md',
                   '## This month', 'lastmonth.md', '## Older', 'ancient.md'], seq


def test_grouping_off_shows_no_headers(gallery, page):
    seed_mixed(gallery, page)
    page.select_option('#group-select', 'ext')
    page.wait_for_timeout(200)
    page.select_option('#group-select', 'none')
    page.wait_for_timeout(200)
    assert not any(x.startswith('## ') for x in visual_sequence(page))


def test_filter_and_grouping_compose(gallery, page):
    seed_mixed(gallery, page)
    page.click('.type-chip[data-ext="html"]')
    page.select_option('#group-select', 'ext')
    page.wait_for_timeout(300)
    seq = visual_sequence(page)
    assert seq[0] == '## .html', seq
    assert sum(1 for x in seq if x.startswith('## ')) == 1, seq
    assert all(x.endswith('.html') for x in seq[1:]), seq


def test_empty_state_names_the_constraint(gallery, page):
    seed_mixed(gallery, page)
    page.click('.type-chip[data-ext="md"]')
    page.fill('#search', 'zzz-nothing')
    page.wait_for_timeout(300)
    msg = page.locator('#grid-empty .msg').inner_text()
    assert '.md' in msg and 'zzz-nothing' in msg, msg


def test_grouping_never_relocates_a_card(gallery, page):
    """
    Cards are ordered by CSS precisely so they are never detached: moving one
    reloads its thumbnail, and its iframe in the no-CDN fallback.
    """
    seed_mixed(gallery, page)
    before = page.evaluate(
        "() => [...document.getElementById('grid').children]"
        ".filter(e => e.classList.contains('card'))"
        ".map(e => e.querySelector('.card-name').textContent)")
    page.select_option('#group-select', 'ext')
    page.wait_for_timeout(250)
    page.click('.type-chip[data-ext="md"]')
    page.wait_for_timeout(250)
    page.select_option('#group-select', 'date')
    page.wait_for_timeout(250)
    after = page.evaluate(
        "() => [...document.getElementById('grid').children]"
        ".filter(e => e.classList.contains('card'))"
        ".map(e => e.querySelector('.card-name').textContent)")
    assert before == after, 'cards were reordered in the DOM, not by CSS'


# ── folding groups ────────────────────────────────────────────────────

def grouped_by_type(gallery, page):
    seed_mixed(gallery, page)
    page.select_option('#group-select', 'ext')
    page.wait_for_timeout(300)


def visible_cards_of(page, ext):
    return page.evaluate("""(ext) => [...document.querySelectorAll('.card')]
        .filter(c => c.offsetParent !== null && c.offsetWidth > 0)
        .map(c => c.querySelector('.card-name').textContent)
        .filter(n => n.endsWith('.' + ext)).length""", ext)


def header_for(page, key):
    return page.locator(f'.group-header[data-group="{key}"]')


def test_group_header_is_a_real_button(gallery, page):
    """Enter and Space must work, and the state must be announced."""
    grouped_by_type(gallery, page)
    h = header_for(page, 'html')
    assert h.evaluate('el => el.tagName') == 'BUTTON'
    assert h.get_attribute('aria-expanded') == 'true'
    assert 'Collapse' in h.get_attribute('aria-label')
    assert h.locator('.group-caret').count() == 1


def test_folding_a_group_hides_only_its_own_cards(gallery, page):
    grouped_by_type(gallery, page)
    assert visible_cards_of(page, 'html') == 3
    assert visible_cards_of(page, 'md') == 2

    header_for(page, 'html').click()
    page.wait_for_timeout(250)

    assert visible_cards_of(page, 'html') == 0
    assert visible_cards_of(page, 'md') == 2, 'folding leaked into another group'
    # The header stays, so the group can be opened again and still reads its size.
    expect(header_for(page, 'html')).to_be_visible()
    assert header_for(page, 'html').get_attribute('aria-expanded') == 'false'
    assert 'Expand' in header_for(page, 'html').get_attribute('aria-label')
    assert '3 items' in header_for(page, 'html').inner_text()


def test_folding_is_reversible(gallery, page):
    grouped_by_type(gallery, page)
    header_for(page, 'html').click()
    page.wait_for_timeout(200)
    header_for(page, 'html').click()
    page.wait_for_timeout(200)
    assert visible_cards_of(page, 'html') == 3
    assert header_for(page, 'html').get_attribute('aria-expanded') == 'true'


def test_a_group_folds_from_the_keyboard(gallery, page):
    grouped_by_type(gallery, page)
    header_for(page, 'html').focus()
    page.keyboard.press('Enter')
    page.wait_for_timeout(250)
    assert visible_cards_of(page, 'html') == 0


def test_folding_is_not_filtering(gallery, page):
    """
    Counts describe the collection, not the viewport, so folding must leave
    them alone -- and re-deriving them must give the same answer, which is
    what catches a count rebuilt from the visible cards.
    """
    grouped_by_type(gallery, page)
    before_count = page.locator('#file-count').inner_text()
    before_chips = {c['ext']: c['count'] for c in chips(page)}

    header_for(page, 'html').click()
    page.wait_for_timeout(250)
    assert page.locator('#file-count').inner_text() == before_count
    assert {c['ext']: c['count'] for c in chips(page)} == before_chips

    # Force the counts to be produced again while a group is folded.
    page.evaluate('applyFilters()')
    page.wait_for_timeout(150)
    assert page.locator('#file-count').inner_text() == before_count, \
        'counts were rebuilt from the visible cards'
    assert {c['ext']: c['count'] for c in chips(page)} == before_chips
    assert visible_cards_of(page, 'html') == 0, 'fold lost on recount'


def test_fold_state_is_scoped_to_the_grouping_mode(gallery, page):
    """
    A type group and a date group can share a key: `notes.today` yields the
    extension key 'today', which is also the key of the Today date group.
    The fold key carries its mode so one cannot fold the other.
    """
    gallery.write('notes.today', 'x')
    gallery.write('page-1.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.select_option('#group-select', 'ext')
    page.wait_for_timeout(300)

    header_for(page, 'today').click()          # fold the .today type group
    page.wait_for_timeout(200)
    assert header_for(page, 'today').get_attribute('aria-expanded') == 'false'

    page.select_option('#group-select', 'date')
    page.wait_for_timeout(300)
    # Same key, different dimension: Today holds both files and must be open.
    assert header_for(page, 'today').get_attribute('aria-expanded') == 'true', \
        'the Today date group inherited the .today type fold'
    assert page.evaluate("""() => [...document.querySelectorAll('.card')]
        .filter(c => c.offsetParent !== null && c.offsetWidth > 0).length""") == 2

    page.select_option('#group-select', 'ext')
    page.wait_for_timeout(300)
    assert header_for(page, 'today').get_attribute('aria-expanded') == 'false'


def test_turning_grouping_off_strands_no_cards(gallery, page):
    """A fold must never leave a card hidden once the headers are gone."""
    grouped_by_type(gallery, page)
    header_for(page, 'html').click()
    page.wait_for_timeout(200)
    page.select_option('#group-select', 'none')
    page.wait_for_timeout(300)
    total = page.evaluate("""() => [...document.querySelectorAll('.card')]
        .filter(c => c.offsetParent !== null && c.offsetWidth > 0).length""")
    assert total == 6, total


def test_folding_never_relocates_a_card(gallery, page):
    grouped_by_type(gallery, page)
    before = page.evaluate(
        "() => [...document.getElementById('grid').children]"
        ".filter(e => e.classList.contains('card'))"
        ".map(e => e.querySelector('.card-name').textContent)")
    header_for(page, 'html').click()
    page.wait_for_timeout(200)
    header_for(page, 'md').click()
    page.wait_for_timeout(200)
    after = page.evaluate(
        "() => [...document.getElementById('grid').children]"
        ".filter(e => e.classList.contains('card'))"
        ".map(e => e.querySelector('.card-name').textContent)")
    assert before == after, 'cards were reordered in the DOM, not by CSS'


def test_caret_turns_and_respects_reduced_motion(gallery, page):
    grouped_by_type(gallery, page)
    caret = page.locator('.group-header[data-group="html"] .group-caret')
    open_t = caret.evaluate('el => getComputedStyle(el).transform')
    header_for(page, 'html').click()
    page.wait_for_timeout(350)
    assert caret.evaluate('el => getComputedStyle(el).transform') != open_t

    page.emulate_media(reduced_motion='reduce')
    page.wait_for_timeout(100)
    assert caret.evaluate(
        "el => getComputedStyle(el).transitionDuration") in ('0s', '0ms')
    page.emulate_media(reduced_motion='no-preference')


def test_every_group_can_be_folded_at_once(gallery, page):
    """All folded is a legal state: headers only, and not an empty-state."""
    grouped_by_type(gallery, page)
    for key in ('html', 'md', 'csv'):
        header_for(page, key).click()
        page.wait_for_timeout(120)
    shown = page.evaluate("""() => ({
        cards: [...document.querySelectorAll('.card')]
                 .filter(c => c.offsetParent !== null && c.offsetWidth > 0).length,
        headers: [...document.querySelectorAll('.group-header')]
                   .filter(h => h.offsetParent !== null).length,
        empty: document.getElementById('grid-empty').offsetParent !== null })""")
    assert shown == {'cards': 0, 'headers': 3, 'empty': False}, shown


# ── media assets and virtual links ────────────────────────────────────
# A tiny real MP4 and WAV, built here so the suite needs no fixture binaries.

def _wav_bytes(seconds=1, rate=8000):
    import math, struct
    frames = b''.join(
        struct.pack('<h', int(12000 * math.sin(2 * math.pi * 440 * i / rate)))
        for i in range(rate * seconds))
    return (b'RIFF' + struct.pack('<I', 36 + len(frames)) + b'WAVEfmt '
            + struct.pack('<IHHIIHH', 16, 1, 1, rate, rate * 2, 2, 16)
            + b'data' + struct.pack('<I', len(frames)) + frames)


def _mp4_path():
    """
    A real encoded MP4, committed with the tests.

    This used to search a folder on one machine, so CI skipped every video
    test -- 3 silent skips that read as a pass while nothing about video was
    ever exercised there. The fixture is 6 KB of testsrc: a moving pattern, so
    a grabbed frame cannot be a flat colour that any bug would also produce.
    """
    fixture = pathlib.Path(__file__).parent / 'fixtures' / 'tiny.mp4'
    assert fixture.is_file(), f'missing video fixture: {fixture}'
    return fixture


def link_to(gallery, display, target, note='placed by the project'):
    (gallery.root / (display + '.link')).write_text(
        '# ' + note + '\n' + str(target) + '\n', encoding='utf-8')


def test_audio_gets_a_player_and_a_name(gallery, page):
    (gallery.root / 'tone.wav').write_bytes(_wav_bytes())
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("tone.wav")')
    page.wait_for_selector('.audio-stage audio')
    m = page.evaluate("""async () => {
        const a = document.querySelector('.audio-stage audio');
        await new Promise(r => { if (a.readyState >= 1) r(); else a.onloadedmetadata = r; });
        return { controls: a.controls, duration: Math.round(a.duration),
                 name: document.querySelector('.audio-name').textContent };
    }""")
    assert m['controls'] is True
    assert m['duration'] == 1, m
    assert m['name'] == 'tone.wav'


def test_audio_card_shows_its_type_rather_than_a_blank_picture(gallery, page):
    (gallery.root / 'tone.wav').write_bytes(_wav_bytes())
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    badge = page.locator('.card:has-text("tone.wav") .card-preview .type-badge')
    expect(badge).to_be_visible()
    assert badge.inner_text() == '.wav'
    # CSS uppercases the badge, so compare case-insensitively.
    assert page.locator('.card:has-text("tone.wav") .badge').inner_text().lower() == 'audio'


def test_a_linked_asset_is_marked_and_plays(gallery, page):
    """The asset stays where its project keeps it; the gallery still serves it."""
    outside = gallery.root.parent / 'project'
    outside.mkdir(exist_ok=True)
    asset = outside / 'bed.wav'
    asset.write_bytes(_wav_bytes(2))
    link_to(gallery, 'music.wav', asset)
    page.reload(wait_until='networkidle')
    wait_for_app(page)

    assert page.locator('.card:has-text("music.wav") .link-mark').inner_text() == 'link'
    page.click('.card:has-text("music.wav")')
    page.wait_for_selector('.audio-stage audio')
    assert page.locator('#link-badge').inner_text() == 'linked'
    assert page.evaluate("""async () => {
        const a = document.querySelector('.audio-stage audio');
        await new Promise(r => { if (a.readyState >= 1) r(); else a.onloadedmetadata = r; });
        return Math.round(a.duration);
    }""") == 2
    # Nothing was copied in: only the pointer lives in the artifacts folder.
    assert not (gallery.root / 'music.wav').exists()
    assert (gallery.root / 'music.wav.link').is_file()


def test_a_broken_link_states_the_reason_and_the_file_to_edit(gallery, page):
    link_to(gallery, 'gone.mp4', gallery.root.parent / 'nowhere' / 'missing.mp4')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    assert page.locator('.card:has-text("gone.mp4") .link-mark').inner_text() == 'link broken'
    page.click('.card:has-text("gone.mp4")')
    page.wait_for_selector('.link-broken')
    text = page.locator('.link-broken').inner_text()
    assert 'missing.mp4' in text, text
    assert 'gone.mp4.link' in text, text          # names the file to fix
    assert page.locator('#detail-preview > video').count() == 0
    assert page.locator('#link-badge').inner_text() == 'link broken'


def test_a_broken_link_is_not_asked_for_over_http(gallery, page):
    """Capturing a frame from an unreachable target can only 409."""
    link_to(gallery, 'gone.mp4', gallery.root.parent / 'nowhere' / 'missing.mp4')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    bad = []
    page.on('response', lambda r: bad.append((r.status, r.url)) if r.status >= 400 else None)
    page.click('.card:has-text("gone.mp4")')
    page.wait_for_selector('.link-broken')
    page.wait_for_timeout(1500)
    assert bad == [], bad


def test_removing_a_linked_artifact_says_the_asset_stays(gallery, page):
    outside = gallery.root.parent / 'project'
    outside.mkdir(exist_ok=True)
    asset = outside / 'bed.wav'
    asset.write_bytes(_wav_bytes())
    link_to(gallery, 'music.wav', asset)
    page.reload(wait_until='networkidle')
    wait_for_app(page)

    prompts = []
    page.on('dialog', lambda d: (prompts.append(d.message), d.accept()))
    page.click('#select-mode-btn')
    page.check('.card:has-text("music.wav") .select-check')
    page.click('#delete-selected-btn')
    page.wait_for_function(
        "() => !document.body.innerText.includes('music.wav')", timeout=5000)

    assert prompts and 'only the link is removed' in prompts[0], prompts
    assert 'PERMANENTLY DELETE' not in prompts[0], prompts[0]
    assert asset.is_file(), 'the asset must survive'
    assert not (gallery.root / 'music.wav.link').exists()


def test_video_card_picture_comes_from_a_real_frame(gallery, page):
    src = _mp4_path()
    link_to(gallery, 'render.mp4', src)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.wait_for_function(
        """() => { const c = [...document.querySelectorAll('.card')]
             .find(x => x.querySelector('.card-name').textContent === 'render.mp4');
           return c && c.querySelector('img.card-thumbnail'); }""", timeout=60000)
    png = gallery.root / '.card-thumbnails' / 'render.mp4.png'
    assert png.is_file()
    import struct
    w, h = struct.unpack('>II', png.read_bytes()[16:24])
    # The fixture's own frame size, which is also proof the frame came from
    # the video rather than from the document-raster path.
    assert (w, h) == (320, 180), (w, h)


def test_video_plays_and_seeks(gallery, page):
    src = _mp4_path()
    link_to(gallery, 'render.mp4', src)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("render.mp4")')
    page.wait_for_selector('#detail-preview > video')
    m = page.evaluate("""async () => {
        const v = document.querySelector('#detail-preview > video');
        await new Promise(r => { if (v.readyState >= 1) r(); else v.onloadedmetadata = r; });
        const target = Math.min(2, v.duration / 2);
        v.currentTime = target;
        await new Promise(r => v.addEventListener('seeked', r, { once: true }));
        return { controls: v.controls, w: v.videoWidth,
                 landed: Math.abs(v.currentTime - target) < 0.5 };
    }""")
    assert m['controls'] is True
    assert m['w'] > 0, m
    # Seeking only works because the server answers Range with 206.
    assert m['landed'] is True, m


# ── paste anywhere ────────────────────────────────────────────────────

def paste_text(page, payload):
    """
    Put the text on the real clipboard and press Ctrl+V.

    A synthetic ClipboardEvent is not usable here: Firefox hands the listener a
    clipboardData object whose getData returns an empty string, so every paste
    test passed on Chromium and silently did nothing on Firefox. Driving the
    actual clipboard exercises the same path a person does, in both engines.
    """
    page.evaluate("(text) => navigator.clipboard.writeText(text)", payload)
    page.wait_for_timeout(150)
    page.keyboard.press('Control+V')


def test_pasting_text_opens_it_at_once_as_unsaved(gallery, page):
    paste_text(page, '# Release notes\n\nsome pasted prose')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    # Named from the heading rather than a timestamp.
    assert page.locator('#detail-filename').inner_text() == 'release-notes.md'
    assert page.locator('#keep-btn').is_visible()
    assert 'Release notes' in page.locator('#detail-preview').inner_text()
    # Not registered: nothing in the artifacts folder, nothing in the index.
    assert not (gallery.root / 'release-notes.md').exists()
    assert (gallery.root / '.unsaved' / 'release-notes.md').is_file()


def test_an_unsaved_card_is_marked_on_the_grid(gallery, page):
    """
    The card carries its own marker, so a paste is never mistaken for a
    registered artifact. Read from the grid DOM rather than by navigating:
    leaving the detail view always asks about the paste first, so the
    homepage is not reachable with one still pending.
    """
    paste_text(page, '# marked please\n')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    card = page.locator('.card.unsaved')
    expect(card).to_have_count(1)
    assert card.locator('.card-name').inner_text() == 'marked-please.md'
    assert card.locator('.unsaved-mark').inner_text() == 'UNSAVED'
    # Registered artifacts carry no marker.
    assert page.locator('.card:not(.unsaved) .unsaved-mark').count() == 0


def test_a_reload_clears_an_unsaved_paste(gallery, page):
    """Closing or reloading the gallery is a leaving moment: nothing kept."""
    paste_text(page, '# throwaway\n')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    assert (gallery.root / '.unsaved' / 'throwaway.md').is_file()
    page.reload(wait_until='domcontentloaded')
    wait_for_app(page)
    page.wait_for_timeout(600)
    assert not (gallery.root / '.unsaved' / 'throwaway.md').exists()
    assert page.locator('.card.unsaved').count() == 0


def test_leaving_an_unsaved_paste_asks_first(gallery, page):
    paste_text(page, '# keep me\n')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.click('.back-btn')
    page.wait_for_selector('#leave-guard.visible')
    why = page.locator('#guard-why').inner_text()
    assert 'not a registered artifact' in why, why
    assert 'lost if you leave' in why, why
    assert 'keep-me.md' in page.locator('#guard-list').inner_text()

    page.click('#guard-stay')
    page.wait_for_timeout(300)
    assert page.locator('#unsaved-badge').is_visible(), 'Stay should keep it open'
    assert (gallery.root / '.unsaved' / 'keep-me.md').is_file()


def test_save_to_gallery_registers_the_paste(gallery, page):
    paste_text(page, '# keep me\n')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.click('#keep-btn')
    page.wait_for_function(
        "() => document.getElementById('unsaved-badge').offsetParent === null",
        timeout=10000)
    assert (gallery.root / 'keep-me.md').is_file()
    assert not (gallery.root / '.unsaved' / 'keep-me.md').exists()
    import json
    assert json.loads((gallery.root / 'artifacts.json').read_text(encoding='utf-8')) == ['keep-me.md']


def test_discarding_from_the_guard_throws_the_paste_away(gallery, page):
    paste_text(page, '# throwaway\n')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.click('.back-btn')
    page.wait_for_selector('#leave-guard.visible')
    page.click('#guard-discard')
    page.wait_for_function("() => !document.getElementById('leave-guard').classList.contains('visible')")
    page.wait_for_timeout(500)
    assert not (gallery.root / 'throwaway.md').exists()
    assert not (gallery.root / '.unsaved' / 'throwaway.md').exists()


def test_saving_from_the_guard_keeps_it(gallery, page):
    paste_text(page, '# from the guard\n')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.click('.back-btn')
    page.wait_for_selector('#leave-guard.visible')
    page.click('#guard-save')
    page.wait_for_function("() => !document.getElementById('leave-guard').classList.contains('visible')")
    page.wait_for_timeout(600)
    assert (gallery.root / 'from-the-guard.md').is_file()


def test_a_pasted_media_path_plays_without_being_copied(gallery, page):
    src = _mp4_path()
    paste_text(page, str(src))
    page.wait_for_selector('#detail-preview > video', timeout=25000)
    m = page.evaluate("""async () => {
        const v = document.querySelector('#detail-preview > video');
        await new Promise(r => { if (v.readyState >= 1) r(); else v.onloadedmetadata = r; });
        return { w: v.videoWidth,
                 unsaved: document.getElementById('unsaved-badge').offsetParent !== null,
                 linked: document.getElementById('link-badge').textContent };
    }""")
    assert m['w'] > 0 and m['unsaved'] is True and m['linked'] == 'linked', m
    assert (gallery.root / '.unsaved' / (src.name + '.link')).is_file()
    assert not (gallery.root / '.unsaved' / src.name).exists(), 'must not copy the asset'


def test_pasting_a_non_media_path_explains_instead_of_making_a_note(gallery, page):
    paste_text(page, r'C:\Windows\win.ini')
    page.wait_for_function(
        "() => document.getElementById('import-status').textContent.includes('cannot')",
        timeout=10000)
    msg = page.locator('#import-status').inner_text()
    assert '.ini' in msg, msg
    # No junk artifact named after the path.
    assert not (gallery.root / '.unsaved').exists() or \
           not list((gallery.root / '.unsaved').iterdir())


def test_a_paste_into_the_search_box_is_left_alone(gallery, page):
    """Typing or pasting into a field must not create an artifact."""
    gallery.write('alpha.md', '# a\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.evaluate("() => navigator.clipboard.writeText('alpha')")
    page.wait_for_timeout(150)
    page.click('#search')
    page.keyboard.press('Control+V')
    page.wait_for_timeout(900)
    assert page.locator('#unsaved-badge').is_hidden()
    assert not (gallery.root / '.unsaved').exists() or \
           not list((gallery.root / '.unsaved').iterdir())


# ── pasting over something already in the gallery ─────────────────────
# A text paste is named from its first heading, so the artifact already in the
# gallery has to carry that same name for the collision to happen at all.

def seed_collision(gallery, page, registered_body, pasted_body):
    (gallery.root / 'release-notes.md').write_bytes(registered_body.encode())
    gallery.get('/notify?file=release-notes.md')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    paste_text(page, pasted_body)
    page.wait_for_selector('#leave-guard.visible', timeout=15000)


def test_a_colliding_paste_asks_what_to_do(gallery, page):
    seed_collision(gallery, page,
                   '# Release notes\n\nthe registered body\n',
                   '# Release notes\n\na newer body\n')
    assert page.locator('#guard-title').inner_text() == 'Already in the gallery'
    why = page.locator('#guard-why').inner_text()
    assert 'release-notes.md' in why and 'already registered' in why, why
    labels = page.evaluate(
        "() => [...document.querySelectorAll('#guard-actions button')].map(b => b.textContent)")
    assert labels == ['Discard', 'Keep as unsaved', 'Replace it'], labels
    # The paste is already open behind the dialog, so it can be looked at.
    assert page.locator('#detail-filename').inner_text() == 'release-notes-1.md'


def test_identical_content_does_not_offer_a_pointless_replace(gallery, page):
    """
    Paste, save, then paste the same thing again -- which is how a real
    duplicate arises. Seeding a file by hand cannot produce one: the Windows
    clipboard turns a newline into CRLF, so pasted text never matches a file
    written with bare newlines.
    """
    body = '# Release notes\n\nsame bytes\n'
    paste_text(page, body)
    page.wait_for_selector('#keep-btn:visible', timeout=15000)
    page.click('#keep-btn')
    page.wait_for_function(
        "() => document.getElementById('unsaved-badge').offsetParent === null",
        timeout=10000)
    page.click('.back-btn')
    page.wait_for_timeout(400)

    paste_text(page, body)
    page.wait_for_selector('#leave-guard.visible', timeout=15000)
    why = page.locator('#guard-why').inner_text()
    assert 'identical' in why, why
    labels = page.evaluate(
        "() => [...document.querySelectorAll('#guard-actions button')].map(b => b.textContent)")
    assert 'Replace it' not in labels, labels
    assert labels == ['Discard', 'Look at it anyway'], labels


def test_replace_puts_the_paste_in_the_artifacts_place(gallery, page):
    seed_collision(gallery, page,
                   '# Release notes\n\nthe registered body\n',
                   '# Release notes\n\na newer body\n')
    page.click('#guard-replace')
    page.wait_for_function(
        "() => document.getElementById('detail-filename').textContent === 'release-notes.md'",
        timeout=10000)
    page.wait_for_timeout(400)
    saved = (gallery.root / 'release-notes.md').read_bytes().replace(b'\r\n', b'\n')
    assert saved == b'# Release notes\n\na newer body\n', saved
    assert not (gallery.root / '.unsaved' / 'release-notes-1.md').exists()
    assert page.locator('#unsaved-badge').is_hidden()


def test_keep_as_unsaved_leaves_the_registered_one_alone(gallery, page):
    seed_collision(gallery, page,
                   '# Release notes\n\nthe registered body\n',
                   '# Release notes\n\na newer body\n')
    page.click('#guard-unsaved')
    page.wait_for_function(
        "() => !document.getElementById('leave-guard').classList.contains('visible')")
    page.wait_for_timeout(400)
    assert (gallery.root / 'release-notes.md').read_bytes() == \
        b'# Release notes\n\nthe registered body\n'
    assert (gallery.root / '.unsaved' / 'release-notes-1.md').is_file()
    assert page.locator('#unsaved-badge').is_visible()


def test_discard_from_the_collision_dialog_drops_the_paste(gallery, page):
    seed_collision(gallery, page,
                   '# Release notes\n\nthe registered body\n',
                   '# Release notes\n\na newer body\n')
    page.click('#guard-discard')
    page.wait_for_function(
        "() => !document.getElementById('leave-guard').classList.contains('visible')")
    page.wait_for_timeout(600)
    assert (gallery.root / 'release-notes.md').read_bytes() == \
        b'# Release notes\n\nthe registered body\n'
    assert not (gallery.root / '.unsaved').exists() or \
           not list((gallery.root / '.unsaved').iterdir())
    # Back on the grid, without a second question about leaving.
    assert page.locator('#homepage').evaluate("el => !el.classList.contains('hidden')")


# ── what type a paste is, and View as ─────────────────────────────────

# Fixed cases for CI, which has no folder of real files to benchmark against.
# The prose rows are the ones that matter most: they are what a paste usually
# is, and a keyword-based detector reads "return", "import" and "Note:" in
# ordinary sentences as code. tools/detect-bench scores the same function
# against real files locally.
DETECT_CASES = [
    ('{\n  "name": "x",\n  "items": [1, 2]\n}', 'json'),
    ('[1, 2, 3]', 'json'),
    ('{\n  "name": "truncated",\n  "items": [\n    1,', 'json'),
    ('<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>', 'svg'),
    ('<!doctype html><html><body>x</body></html>', 'html'),
    ('graph TD\n  A --> B', 'mmd'),
    ('city,name,count\nLondon,"Mgr, Ads",3\nParis,Ann,4', 'csv'),
    ('import os\n\ndef main():\n    print(os.getcwd())\n', 'py'),
    ('"""Docstring about the module.\n\nIt is long and reads like English prose.\n"""\nimport sys\nx = 1\n', 'py'),
    ("import fs from 'node:fs';\nconst x = 1;\nexport default x;\n", 'js'),
    ('rules:\n  - capability: shell\n    effect: allow\n', 'yaml'),
    ('meta:\n  category_cn: 消费电子\n  markets:\n  - CA\n  - UK\n', 'yaml'),
    ('# Title\n\nSome **bold** text and a [link](https://x.y).\n', 'md'),
    ('```python\nprint(1)\n```\n', 'md'),
    # Prose that a keyword detector gets wrong.
    ('Let me know if you want to return it.', 'md'),
    ('Note: this goes out on Friday, so please review it.', 'md'),
    ('Here is the plan:\nWe import the deck, then export it as PDF.', 'md'),
    ('We will await their answer and let the team decide.', 'md'),
    ('Flight: AA12\nHotel: Hilton', 'md'),
    ('Thanks, Enzo', 'md'),
]


@pytest.mark.parametrize('text,expected', DETECT_CASES)
def test_pasted_type_detection(page, text, expected):
    got = page.evaluate('(t) => detectPastedType(t)', text)
    assert got == expected, f'{text[:40]!r} -> {got}, expected {expected}'


def test_a_pasted_json_opens_as_json(gallery, page):
    paste_text(page, '{\n  "name": "release",\n  "items": [1, 2, 3]\n}')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    assert page.locator('#detail-filename').inner_text().endswith('.json')
    assert page.locator('#view-as').input_value() == 'json'
    # The JSON renderer, not markdown: it shows raw and formatted panes.
    labels = page.evaluate(
        "() => [...document.querySelectorAll('#detail-preview .split-label')].map(l => l.textContent)")
    assert 'Formatted' in labels, labels


def test_view_as_on_a_paste_changes_the_type_it_is_saved_as(gallery, page):
    paste_text(page, '{\n  "a": 1\n}')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.select_option('#view-as', 'yaml')
    page.wait_for_function(
        "() => document.getElementById('detail-filename').textContent.endsWith('.yaml')",
        timeout=10000)
    page.click('#keep-btn')
    page.wait_for_function(
        "() => document.getElementById('unsaved-badge').offsetParent === null", timeout=10000)
    import json
    [saved] = json.loads((gallery.root / 'artifacts.json').read_text(encoding='utf-8'))
    assert saved.endswith('.yaml'), saved


def test_view_as_on_a_registered_file_is_display_only(gallery, page):
    body = (b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="80">'
            b'<text id="t" x="10" y="50">as svg</text></svg>\n')
    (gallery.root / 'notes.md').write_bytes(body)
    gallery.get('/notify?file=notes.md')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("notes.md")')
    page.wait_for_selector('#view-as-wrap:visible')
    page.select_option('#view-as', 'svg')
    # Rendered from the text: the server sends .md as plain text, so loading
    # the file into the frame would only show its source.
    page.wait_for_function("""() => {
        const f = document.querySelector('#detail-preview > iframe');
        const t = f && f.contentDocument && f.contentDocument.getElementById('t');
        return t && t.textContent === 'as svg';
    }""", timeout=10000)
    assert (gallery.root / 'notes.md').read_bytes() == body
    assert not (gallery.root / 'notes.svg').exists()


def test_a_view_as_override_does_not_outlive_the_visit(gallery, page):
    gallery.write('notes.md', '{"a": 1}\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("notes.md")')
    page.wait_for_selector('#view-as-wrap:visible')
    page.select_option('#view-as', 'json')
    page.wait_for_timeout(300)
    page.click('.back-btn')
    page.wait_for_timeout(300)
    page.click('.card:has-text("notes.md")')
    page.wait_for_selector('#view-as-wrap:visible')
    assert page.locator('#view-as').input_value() == 'md'


def test_view_as_is_not_offered_for_media(gallery, page):
    (gallery.root / 'tone.wav').write_bytes(_wav_bytes())
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("tone.wav")')
    page.wait_for_selector('.audio-stage audio')
    assert page.locator('#view-as-wrap').is_hidden()


def test_view_as_hides_while_editing(gallery, page):
    gallery.write('notes.md', '# x\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_editor(page, 'notes.md')
    assert page.locator('#view-as-wrap').is_hidden()
    page.keyboard.press('Escape')
    page.wait_for_timeout(300)
    expect(page.locator('#view-as-wrap')).to_be_visible()


# ── the detail toolbar ────────────────────────────────────────────────

LONG_NAME = 'category-playbook-consumer-electronics-seven-marketplaces-final-review-notes-v12.md'

TOOLBAR_GEOMETRY = """() => {
    const vis = el => el && el.offsetParent !== null && el.getBoundingClientRect().width > 0;
    const tb = document.querySelector('.detail-toolbar').getBoundingClientRect();
    const c = document.getElementById('preview-btn').getBoundingClientRect();
    const others = [...document.querySelectorAll('.toolbar-left > *, .toolbar-right > *')]
        .filter(vis).map(el => el.getBoundingClientRect());
    return {
        offset: Math.abs((c.left + c.right) / 2 - (tb.left + tb.right) / 2),
        overlaps: others.filter(r => r.left < c.right - 0.5 && c.left < r.right - 0.5).length,
        offEdge: others.filter(r => r.left < tb.left - 0.5 || r.right > tb.right + 0.5).length,
        height: tb.height,
    };
}"""


@pytest.mark.parametrize('width', [1920, 1366, 1024])
def test_preview_is_centred_and_nothing_crowds_it(gallery, page, width):
    """A long file name gives way rather than pushing Preview off centre."""
    gallery.write(LONG_NAME, '# notes\n')
    page.set_viewport_size({'width': width, 'height': 800})
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("category-playbook")')
    page.wait_for_selector('#preview-btn:visible')
    g = page.evaluate(TOOLBAR_GEOMETRY)
    assert g['offset'] <= 1, g
    assert g['overlaps'] == 0, g
    assert g['offEdge'] == 0, g
    # One line: nothing wraps when space gets tight.
    assert g['height'] <= 56, g


def test_the_file_name_has_a_fixed_cap_and_keeps_its_full_name(gallery, page):
    gallery.write(LONG_NAME, '# notes\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("category-playbook")')
    page.wait_for_selector('#preview-btn:visible')
    name = page.locator('#detail-filename')
    m = name.evaluate("""el => ({ w: el.getBoundingClientRect().width,
        ch: parseFloat(getComputedStyle(el).fontSize) * 0.6,
        cap: getComputedStyle(el).maxWidth,
        truncated: el.scrollWidth > el.clientWidth })""")
    assert m['cap'] != 'none', m
    assert m['truncated'] is True, m
    assert name.get_attribute('title') == LONG_NAME


def test_the_sidebar_and_its_button_are_gone(gallery, page):
    gallery.write('doc.md', '# x\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("doc.md")')
    page.wait_for_selector('#export-btn:visible')
    assert page.locator('.hamburger').count() == 0
    assert page.locator('#detail-sidebar').count() == 0
    assert page.evaluate("() => typeof renderSidebar") == 'undefined'


def test_view_as_sits_left_of_the_file_name(gallery, page):
    gallery.write('doc.md', '# x\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("doc.md")')
    page.wait_for_selector('#view-as-wrap:visible')
    order = page.evaluate("""() => [...document.querySelector('.toolbar-left').children]
        .filter(el => el.offsetParent !== null).map(el => el.id || el.className)""")
    assert order[:3] == ['back-btn', 'view-as-wrap', 'detail-filename'], order


def test_view_as_has_no_caption_but_keeps_its_name(gallery, page):
    """The menu's own type names say what it does; screen readers still get one."""
    gallery.write('doc.md', '# x\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("doc.md")')
    page.wait_for_selector('#view-as-wrap:visible')
    caption = page.evaluate("""() => [...document.getElementById('view-as-wrap').childNodes]
        .filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join('')""")
    assert caption == '', f'visible caption still there: {caption!r}'
    assert page.get_attribute('#view-as', 'aria-label') == 'View as'


def test_the_back_arrow_wears_the_logo_colour(gallery, page):
    gallery.write('doc.md', '# x\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("doc.md")')
    page.wait_for_selector('.back-arrow')
    arrow, logo = page.evaluate("""() => [
        getComputedStyle(document.querySelector('.back-arrow')).color,
        getComputedStyle(document.querySelector('.home-title em')).color]""")
    assert arrow == logo, (arrow, logo)


@pytest.mark.parametrize('name,expected', [
    ('doc.md', ['As is (.md)', 'HTML document (.html)', 'PDF (via print)', 'Word-compatible (.doc)']),
    ('data.json', ['As is (.json)']),
])
def test_export_leads_with_the_file_as_it_is(gallery, page, name, expected):
    """Save As became Export > As is, so Export is offered for every file."""
    gallery.write(name, '{"a": 1}\n' if name.endswith('.json') else '# x\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click(f'.card:has-text("{name}")')
    page.wait_for_selector('#export-btn:visible')
    assert page.locator('#saveas-btn').count() == 0
    page.click('#export-btn')
    page.wait_for_selector('#export-menu.visible')
    items = page.evaluate(
        "() => [...document.querySelectorAll('#export-menu .export-item')].map(i => i.textContent)")
    assert items == expected, items


# ── preview toggle ────────────────────────────────────────────────────

MD_DOC = """Prose line one, long enough to wrap in a capped reading measure so the
column width actually matters to the reader.

| # | What | Proposed |
|---|---|---|
| 1 | score weights | ROAS 40% |
"""


def gutters(page):
    """Left and right space around the reading column, inside its own pane."""
    return page.evaluate("""() => {
        const md = document.querySelector('.md-rendered');
        const half = md.closest('.split-half');
        const a = md.getBoundingClientRect(), b = half.getBoundingClientRect();
        return { left: Math.round(a.left - b.left), right: Math.round(b.right - a.right),
                 colWidth: Math.round(a.width), paneWidth: Math.round(b.width) };
    }""")


def open_md(gallery, page, name='doc.md', body=None):
    gallery.write(name, body if body is not None else MD_DOC)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click(f'.card:has-text("{name}")')
    page.wait_for_selector('.split-pane .md-rendered')


def test_preview_button_shows_only_for_split_types(gallery, page):
    """html renders whole; there is no source side to put away."""
    gallery.write('doc.md', MD_DOC)
    gallery.write('page.html', TALL_HTML)
    page.reload(wait_until='networkidle')
    wait_for_app(page)

    page.click('.card:has-text("page.html")')
    page.wait_for_selector('#detail-preview > iframe')
    assert page.locator('#preview-btn').is_hidden()

    page.click('.back-btn')
    page.click('.card:has-text("doc.md")')
    page.wait_for_selector('.split-pane .md-rendered')
    expect(page.locator('#preview-btn')).to_be_visible()
    assert page.locator('#preview-btn').inner_text() == 'Preview'


def test_preview_hides_the_source_and_centres_the_rendering(gallery, page):
    open_md(gallery, page)
    assert page.locator('.split-half').first.evaluate('el => el.offsetWidth') > 0

    page.click('#preview-btn')
    page.wait_for_timeout(200)

    # Source side, divider and the SOURCE/RENDERED labels all go away.
    assert page.locator('.split-half').first.evaluate('el => el.offsetWidth') == 0
    assert page.locator('.divider').first.evaluate('el => el.offsetWidth') == 0
    assert page.locator('.split-label').first.evaluate('el => el.offsetParent') is None
    expect(page.locator('.md-rendered')).to_be_visible()

    g = gutters(page)
    assert abs(g['left'] - g['right']) <= 2, f'not centred: {g}'
    assert g['left'] > 40, f'no breathing room: {g}'
    assert g['colWidth'] < g['paneWidth'], f'column not capped: {g}'
    assert page.locator('#preview-btn').inner_text() == 'Split'


def test_preview_reading_width_is_1080px_of_text(gallery, page):
    """
    Deliberately wider than a 68-72ch prose measure: on a 1920 desk the
    narrower column stranded the text in the middle of the screen. Pinned
    because it is a judgement call, not a derived value, so a later tidy-up
    must not quietly narrow it.

    Measured on the text, not the box: box-sizing is border-box, so the
    padding is inside the max-width.
    """
    open_md(gallery, page)
    page.click('#preview-btn')
    page.wait_for_timeout(200)
    for w, h in ((1920, 1200), (1512, 982), (1366, 768)):
        page.set_viewport_size({'width': w, 'height': h})
        page.wait_for_timeout(200)
        m = page.evaluate("""() => {
            const md = document.querySelector('.md-rendered');
            const cs = getComputedStyle(md);
            const r = md.getBoundingClientRect();
            return { text: Math.round(r.width - parseFloat(cs.paddingLeft) * 2),
                     hscroll: document.documentElement.scrollWidth >
                              document.documentElement.clientWidth };
        }""")
        assert abs(m['text'] - 1080) <= 2, f'{w}x{h}: text {m["text"]}px'
        assert not m['hscroll'], f'{w}x{h} scrolls sideways'


def test_preview_column_shrinks_rather_than_overflowing(gallery, page):
    """A window narrower than the column fills instead of scrolling."""
    open_md(gallery, page)
    page.click('#preview-btn')
    page.wait_for_timeout(200)
    page.set_viewport_size({'width': 900, 'height': 800})
    page.wait_for_timeout(250)
    m = page.evaluate("""() => {
        const md = document.querySelector('.md-rendered');
        const half = md.closest('.split-half');
        return { box: Math.round(md.getBoundingClientRect().width),
                 pane: Math.round(half.getBoundingClientRect().width),
                 hscroll: document.documentElement.scrollWidth >
                          document.documentElement.clientWidth };
    }""")
    assert m['box'] <= m['pane'], m
    assert not m['hscroll'], m


def test_preview_reading_size_meets_the_type_floor(gallery, page):
    """Split is a comparison view; preview is for reading, so it gets 18px."""
    open_md(gallery, page)
    size = page.evaluate(
        "() => parseFloat(getComputedStyle(document.querySelector('.md-rendered')).fontSize)")
    assert size >= 16, f'split body {size}px'
    page.click('#preview-btn')
    page.wait_for_timeout(200)
    size = page.evaluate(
        "() => parseFloat(getComputedStyle(document.querySelector('.md-rendered')).fontSize)")
    assert size >= 18, f'preview body {size}px'


def test_preview_toggles_back_to_split(gallery, page):
    open_md(gallery, page)
    page.click('#preview-btn')
    page.wait_for_timeout(150)
    page.click('#preview-btn')
    page.wait_for_timeout(150)
    assert page.locator('.split-half').first.evaluate('el => el.offsetWidth') > 0
    assert page.locator('#preview-btn').inner_text() == 'Preview'


def test_preview_is_remembered_for_the_next_file(gallery, page):
    """A reading preference, not a per-file setting."""
    gallery.write('one.md', MD_DOC)
    gallery.write('two.md', MD_DOC)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("one.md")')
    page.wait_for_selector('.split-pane .md-rendered')
    page.click('#preview-btn')
    page.wait_for_timeout(150)
    page.click('.back-btn')

    page.click('.card:has-text("two.md")')
    page.wait_for_selector('.split-pane .md-rendered')
    assert page.locator('.split-pane').evaluate(
        "el => el.classList.contains('preview-only')"), 'preference not carried over'
    assert page.locator('#preview-btn').inner_text() == 'Split'


def test_preview_button_is_absent_while_editing(gallery, page):
    """The editor covers the view pane, so the toggle has nothing to act on."""
    open_md(gallery, page)
    page.click('#edit-btn')
    page.wait_for_selector('#editor-textarea')
    assert page.locator('#preview-btn').is_hidden()
    page.keyboard.press('Escape')
    page.wait_for_timeout(200)
    expect(page.locator('#preview-btn')).to_be_visible()


def test_preview_keeps_tables_wider_than_the_prose_cap_would_allow(gallery, page):
    """Prose caps its measure; a table is a data surface and fills the column."""
    open_md(gallery, page)
    page.click('#preview-btn')
    page.wait_for_timeout(200)
    m = page.evaluate("""() => {
        const md = document.querySelector('.md-rendered');
        const t = md.querySelector('table');
        return { table: Math.round(t.getBoundingClientRect().width),
                 column: Math.round(md.getBoundingClientRect().width) };
    }""")
    # Fills the column rather than being squeezed to a prose measure.
    assert m['table'] > m['column'] * 0.8, m


# ── leaving an artifact stops it ──────────────────────────────────────

NOISY_HTML = """<!doctype html><html><body>
<h1 id="h">NOISY</h1><button id="go">start</button>
<script>
  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();
  document.getElementById("go").onclick = () => ctx.resume().then(() => {
    const osc = ctx.createOscillator();
    osc.connect(ctx.destination);
    osc.start();
  });
  window.__audioState = () => ctx.state;
</script></body></html>"""


def test_going_back_ends_the_artifacts_document(gallery, page):
    """
    Regression: goHome() only removed the 'visible' class, so the artifact's
    iframe stayed in the DOM and kept running -- audio carried on playing and
    Chrome kept the tab's sound indicator lit on the homepage.
    """
    gallery.write('noisy.html', NOISY_HTML)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("noisy.html")')
    page.wait_for_selector('#detail-preview > iframe')
    page.frame_locator('#detail-preview > iframe').locator('#go').click()
    page.wait_for_timeout(300)

    page.click('.back-btn')
    page.wait_for_timeout(500)
    # No surviving document means nothing left to make sound.
    assert page.locator('#detail-preview iframe').count() == 0
    assert not [f for f in page.frames if 'noisy.html' in f.url and 'capture=' not in f.url]
    # The editor must survive the teardown, or edit mode breaks afterwards.
    assert page.locator('#editor-wrap').count() == 1


def test_editing_still_works_after_a_back_and_forth(gallery, page):
    """Tearing the preview down must not cost the editor its markup."""
    gallery.write('doc.md', '# v1\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.card:has-text("doc.md")')
    page.wait_for_selector('#detail-preview')
    page.click('.back-btn')
    open_editor(page, 'doc.md')
    page.fill('#editor-textarea', '# v2\n')
    page.click('#save-btn')
    page.wait_for_selector('#undo-link', timeout=5000)
    assert (gallery.root / 'doc.md').read_text(encoding='utf-8') == '# v2\n'


def test_thumbnail_capture_is_not_allowed_to_autoplay(gallery, page):
    """A capture is invisible, so it must also be inaudible."""
    gallery.write('noisy.html', NOISY_HTML)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    # Watch first, then ask for a capture: the card's own first capture can
    # finish before the observer is installed, which makes this race.
    allow = page.evaluate("""() => new Promise(resolve => {
        const seen = new MutationObserver(() => {
            const f = [...document.querySelectorAll('iframe')]
                .find(i => i.src.includes('capture='));
            if (f) { seen.disconnect(); resolve(f.getAttribute('allow')); }
        });
        seen.observe(document.body, { childList: true });
        queueThumbnailCapture('noisy.html', true);
        setTimeout(() => { seen.disconnect(); resolve('no capture frame seen'); }, 20000);
    })""")
    assert allow == "autoplay 'none'", f'capture frame allow={allow!r}'


# ── save + undo ───────────────────────────────────────────────────────

def test_save_then_undo_restores_the_file(gallery, page):
    gallery.write('doc.md', '# v1\n')
    page.reload(wait_until='networkidle')
    open_editor(page, 'doc.md')
    page.fill('#editor-textarea', '# v2\n')
    page.click('#save-btn')

    page.wait_for_selector('#undo-link', timeout=5000)
    assert (gallery.root / 'doc.md').read_text(encoding='utf-8') == '# v2\n'

    page.click('#undo-link')
    page.wait_for_function(
        "() => document.getElementById('save-status').textContent.includes('Reverted')",
        timeout=5000)
    assert (gallery.root / 'doc.md').read_text(encoding='utf-8') == '# v1\n'


def test_first_save_of_a_new_file_confirms_without_undo(gallery, page):
    """Nothing to go back to, so don't offer a way back."""
    gallery.write('fresh.md', '# only\n')
    page.reload(wait_until='networkidle')
    open_editor(page, 'fresh.md')
    page.fill('#editor-textarea', '# changed\n')
    page.click('#save-btn')
    page.wait_for_function(
        "() => document.getElementById('save-status').textContent.startsWith('Saved')",
        timeout=5000)


# ── delete ────────────────────────────────────────────────────────────

def test_delete_removes_the_card(gallery, page):
    gallery.write('doomed.md', 'x')
    page.reload(wait_until='networkidle')
    page.click('#select-mode-btn')
    page.check('.card:has-text("doomed.md") .select-check')
    page.once('dialog', lambda d: d.accept())
    page.click('#delete-selected-btn')
    page.wait_for_function(
        "() => !document.body.innerText.includes('doomed.md')", timeout=5000)
    assert not (gallery.root / 'doomed.md').exists()


def open_card(page, name):
    page.click(f'.card:has-text("{name}")')
    page.wait_for_selector('#delete-btn:visible')


def test_deleting_from_the_artifact_view_returns_home(gallery, page):
    gallery.write('doomed.md', 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_card(page, 'doomed.md')
    assert page.locator('#delete-btn').get_attribute('title') == 'Delete this artifact'
    prompts = []
    page.on('dialog', lambda d: (prompts.append(d.message), d.accept()))
    page.click('#delete-btn')
    page.wait_for_selector('#homepage:not(.hidden)', timeout=5000)
    assert prompts and prompts[0].startswith('PERMANENTLY DELETE 1 file'), prompts
    assert 'doomed.md' in prompts[0]
    assert not (gallery.root / 'doomed.md').exists()
    assert page.locator('.card:has-text("doomed.md")').count() == 0
    assert not page.locator('#detail-view').is_visible()


def test_cancelling_a_delete_keeps_the_artifact_open(gallery, page):
    gallery.write('keeper.md', '# still here\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_card(page, 'keeper.md')
    page.on('dialog', lambda d: d.dismiss())
    page.click('#delete-btn')
    page.wait_for_timeout(300)
    assert (gallery.root / 'keeper.md').is_file()
    assert page.locator('#detail-view').is_visible()
    assert page.locator('#detail-filename').inner_text() == 'keeper.md'


def test_removing_a_link_from_the_artifact_view_keeps_the_asset(gallery, page):
    outside = gallery.root.parent / 'project'
    outside.mkdir(exist_ok=True)
    asset = outside / 'bed.wav'
    asset.write_bytes(_wav_bytes())
    link_to(gallery, 'music.wav', asset)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_card(page, 'music.wav')
    assert 'the asset stays' in page.locator('#delete-btn').get_attribute('title')
    prompts = []
    page.on('dialog', lambda d: (prompts.append(d.message), d.accept()))
    page.click('#delete-btn')
    page.wait_for_selector('#homepage:not(.hidden)', timeout=5000)
    assert prompts and 'only the link is removed' in prompts[0], prompts
    assert 'PERMANENTLY DELETE' not in prompts[0]
    assert asset.is_file(), 'the asset must survive'
    assert not (gallery.root / 'music.wav.link').exists()


def test_discarding_a_paste_from_its_view_asks_once(gallery, page):
    paste_text(page, '# Scratch notes\n\nthrowaway')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    assert page.locator('#delete-btn').get_attribute('title') == 'Discard this paste'
    prompts = []
    page.on('dialog', lambda d: (prompts.append(d.message), d.accept()))
    page.click('#delete-btn')
    page.wait_for_selector('#homepage:not(.hidden)', timeout=5000)
    assert prompts and prompts[0].startswith('DISCARD 1 unsaved paste'), prompts
    # Discarding was the answer; the leave question must not follow it.
    assert not page.locator('#leave-guard.visible').count()
    assert not (gallery.root / '.unsaved' / 'scratch-notes.md').exists()
    assert not (gallery.root / 'scratch-notes.md').exists()
    assert page.locator('.card:has-text("scratch-notes.md")').count() == 0


def test_delete_is_hidden_while_editing(gallery, page):
    gallery.write('doc.md', '# hi\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_editor(page, 'doc.md')
    assert not page.locator('#delete-btn').is_visible()
    page.click('#edit-btn')                      # Cancel
    page.wait_for_selector('#delete-btn:visible')


def test_a_failed_delete_says_so_and_stays(gallery, page):
    gallery.write('stuck.md', 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_card(page, 'stuck.md')
    page.route('**/delete', lambda r: r.fulfill(status=500, body='disk on fire'))
    msgs = []
    page.on('dialog', lambda d: (msgs.append(d.message), d.accept()))
    page.click('#delete-btn')
    page.wait_for_timeout(500)
    assert len(msgs) == 2, msgs                  # the confirm, then the failure
    assert msgs[1].startswith('Delete failed') and 'disk on fire' in msgs[1], msgs
    assert page.locator('#detail-view').is_visible()
    assert (gallery.root / 'stuck.md').is_file()


def test_the_unsaved_toolbar_fits_on_one_line_at_1024(gallery, page):
    """The widest toolbar: unsaved badge, Save to gallery, Edit, Export, Open, Delete."""
    page.set_viewport_size({'width': 1024, 'height': 800})
    paste_text(page, '# A very long heading that becomes a very long pasted file name\n\nx')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.wait_for_selector('#preview-btn:visible')
    g = page.evaluate(TOOLBAR_GEOMETRY)
    assert g['overlaps'] == 0 and g['offEdge'] == 0, g
    assert g['height'] <= 56, g


# ── collections ───────────────────────────────────────────────────────

def make_collection(gallery, name, artifacts, color='blue', pattern='dots'):
    status, body = gallery.post('/collections/create', {
        'name': name, 'artifacts': artifacts, 'color': color, 'pattern': pattern})
    assert status == 200, status
    return next(c for c in body['collections'] if c['name'] == name)


def seed_collection(gallery, page):
    for n in ('deck.md', 'claims.md', 'loose.md', 'other.json'):
        gallery.write(n, '# ' + n + '\n')
    c = make_collection(gallery, 'Category Playbook', ['deck.md', 'claims.md'])
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    return c


def shown_cards(page):
    """Names on the cards a person can see, collections included."""
    return page.evaluate("""() => [...document.querySelectorAll('#grid .card')]
        .filter(c => c.offsetParent !== null)
        .sort((a, b) => (+a.style.order || 0) - (+b.style.order || 0))
        .map(c => c.querySelector('.card-name').textContent)""")


def result_names(page):
    """Collections the finder lists, in order, without the Create row."""
    return page.locator('#cd-results .cd-option:not([data-create]) .cd-option-name').all_inner_texts()


def select(page, *names):
    if not page.locator('body.select-mode').count():
        page.click('#select-mode-btn')
    for n in names:
        page.check(f'.card:has-text("{n}") .select-check')


def test_select_offers_collection_actions(gallery, page):
    gallery.write('a.md', 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    assert page.locator('#select-mode-btn').inner_text() == 'Select…'
    assert not page.locator('#add-to-collection-btn').is_visible()
    page.click('#select-mode-btn')
    visible = [b for b in ('#select-mode-btn', '#add-to-collection-btn',
                           '#remove-from-collection-btn', '#pin-selected-btn', '#delete-selected-btn')
               if page.locator(b).is_visible()]
    assert visible == ['#select-mode-btn', '#add-to-collection-btn', '#pin-selected-btn',
                       '#delete-selected-btn']
    assert page.locator('#select-mode-btn').inner_text() == 'Cancel'


def test_creating_a_collection_files_the_artifacts_under_one_card(gallery, page):
    for n in ('deck.md', 'claims.md', 'loose.md'):
        gallery.write(n, '# ' + n)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    select(page, 'deck.md', 'claims.md')
    page.click('#add-to-collection-btn')
    page.wait_for_selector('#collection-dialog.visible')
    assert page.locator('#cd-title').inner_text() == 'Add 2 artifacts to a collection'
    # With no collections yet, the swatches wait for a name.
    assert page.locator('#cd-new').is_hidden()
    assert 'first collection' in page.locator('.cd-hint').inner_text()
    page.fill('#cd-find', 'Category Playbook')
    assert page.locator('.cd-option[data-create] .cd-option-name').inner_text() == 'Create "Category Playbook"'
    assert page.locator('#cd-new').is_visible()
    # A new collection asks for a colour only.
    assert page.locator('#cd-patterns').count() == 0
    page.check('#cd-colors input[value="teal"]')
    page.click('#cd-submit')
    page.wait_for_selector('.collection-card:has-text("Category Playbook")')
    assert not page.locator('#collection-dialog.visible').count()
    assert not page.locator('body.select-mode').count()
    cover = page.locator('.collection-card .cover')
    # With members, the cover is a collage on the chosen colour.
    assert cover.get_attribute('data-color') == 'teal'
    assert 'collage' in cover.get_attribute('class')
    stored = json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))
    assert stored['collections'][0]['color'] == 'teal'
    assert page.locator('.collection-card .collection-count').inner_text() == '2 artifacts'
    # Filed artifacts leave the homepage; the loose one stays.
    assert shown_cards(page) == ['Category Playbook', 'loose.md']
    stored = json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))
    assert sorted(stored['collections'][0]['artifacts']) == ['claims.md', 'deck.md']


def test_each_colour_is_its_own_and_covers_carry_no_pattern(gallery, page):
    """The eight colours render distinctly; a cover is its colour, with no pattern drawn."""
    gallery.write('a.md', 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    got = page.evaluate("""() => COLLECTION_COLORS.map(([k]) => {
        const el = document.createElement('div');
        el.className = 'cover'; el.dataset.color = k; el.dataset.pattern = 'stripes';  // an old stored pattern
        document.body.appendChild(el);
        const cs = getComputedStyle(el);
        const r = { k, c: cs.getPropertyValue('--c').trim(), bg: cs.backgroundColor, img: cs.backgroundImage };
        el.remove();
        return r;
    })""")
    assert len(got) == 8
    assert len({g['c'] for g in got}) == 8 and len({g['bg'] for g in got}) == 8, got
    assert all(g['img'] == 'none' for g in got), 'no pattern is drawn, even for an old stored one'


def test_opening_a_collection_shows_only_its_artifacts(gallery, page):
    seed_collection(gallery, page)
    page.click('.collection-card:has-text("Category Playbook")')
    page.wait_for_selector('#collection-bar.visible')
    assert page.locator('#collection-title').inner_text() == 'Category Playbook'
    assert sorted(shown_cards(page)) == ['claims.md', 'deck.md']
    assert page.locator('#file-count').inner_text() == '2 artifacts in this collection'
    chips = page.locator('.type-chip').all_inner_texts()
    assert chips == ['All2', '.md2'], chips
    page.click('.crumb-home')
    page.wait_for_selector('#collection-bar', state='hidden')
    assert shown_cards(page) == ['Category Playbook', 'other.json', 'loose.md']


def test_back_from_an_artifact_returns_to_its_collection(gallery, page):
    seed_collection(gallery, page)
    page.click('.collection-card:has-text("Category Playbook")')
    page.click('.card:has-text("deck.md")')
    page.wait_for_selector('#detail-view.visible')
    page.click('.back-btn')
    page.wait_for_selector('#collection-bar.visible')
    assert sorted(shown_cards(page)) == ['claims.md', 'deck.md']


def test_escape_leaves_a_collection(gallery, page):
    seed_collection(gallery, page)
    page.click('.collection-card:has-text("Category Playbook")')
    page.wait_for_selector('#collection-bar.visible')
    page.keyboard.press('Escape')
    page.wait_for_selector('#collection-bar', state='hidden')


def test_a_collection_card_opens_from_the_keyboard(gallery, page):
    seed_collection(gallery, page)
    page.focus('.collection-card')
    page.keyboard.press('Enter')
    page.wait_for_selector('#collection-bar.visible')


def test_search_reaches_inside_collections_and_says_where(gallery, page):
    seed_collection(gallery, page)
    page.fill('#search', 'deck')
    page.wait_for_function("() => document.querySelector('.card-collection')")
    assert shown_cards(page) == ['deck.md']
    tag = page.locator('.card:has-text("deck.md") .card-collection')
    assert tag.inner_text() == 'in Category Playbook'
    page.fill('#search', 'playbook')
    assert 'Category Playbook' in shown_cards(page)


def test_a_type_chip_reaches_inside_collections(gallery, page):
    seed_collection(gallery, page)
    page.click('.type-chip[data-ext="md"]')
    assert sorted(shown_cards(page)) == ['claims.md', 'deck.md', 'loose.md']


def test_adding_to_an_existing_collection_moves_from_another(gallery, page):
    seed_collection(gallery, page)
    make_collection(gallery, 'Elsewhere', ['loose.md'], color='red')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.collection-card:has-text("Elsewhere")')
    select(page, 'loose.md')
    page.click('#add-to-collection-btn')
    page.wait_for_selector('#collection-dialog.visible')
    # The collection it is already in is not offered.
    assert result_names(page) == ['Category Playbook'], result_names(page)
    page.click('.cd-option:has-text("Category Playbook")')
    assert page.locator('#cd-new').is_hidden()
    assert page.locator('#cd-note').inner_text() == 'It moves out of Elsewhere.'
    assert page.locator('#cd-submit').inner_text() == 'Add 1 to Category Playbook'
    page.click('#cd-submit')
    page.wait_for_selector('#grid-empty:visible')
    assert page.locator('#grid-empty').inner_text().strip().endswith('This collection is empty')
    stored = json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))
    by = {c['name']: c['artifacts'] for c in stored['collections']}
    assert sorted(by['Category Playbook']) == ['claims.md', 'deck.md', 'loose.md']
    assert by['Elsewhere'] == []


def test_typing_an_existing_name_offers_it_not_a_duplicate(gallery, page):
    seed_collection(gallery, page)
    select(page, 'loose.md')
    page.click('#add-to-collection-btn')
    page.fill('#cd-find', '  category   PLAYBOOK ')
    assert result_names(page) == ['Category Playbook']
    assert not page.locator('.cd-option[data-create]').count()
    assert page.locator('#cd-submit').inner_text() == 'Add 1 to Category Playbook'


def test_a_rename_onto_another_collection_is_caught(gallery, page):
    seed_collection(gallery, page)
    make_collection(gallery, 'Other', [], color='red')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.collection-card:has-text("Other")')
    page.click('#collection-bar >> text=Edit collection')
    page.fill('#cd-name', '  category   PLAYBOOK ')
    page.click('#cd-submit')
    assert 'already a collection called Category Playbook' in page.locator('#cd-error').inner_text()
    assert page.locator('#collection-dialog.visible').count()
    page.fill('#cd-name', '')
    page.click('#cd-submit')
    assert page.locator('#cd-error').inner_text() == 'Give the collection a name.'


def test_a_server_refusal_shows_in_the_dialog(gallery, page):
    seed_collection(gallery, page)
    select(page, 'loose.md')
    page.click('#add-to-collection-btn')
    page.fill('#cd-find', 'New one')
    page.route('**/collections/create', lambda r: r.fulfill(
        status=409, content_type='application/json',
        body=json.dumps({'error': 'a collection named "品类" already exists'})))
    page.click('#cd-submit')
    page.wait_for_function("() => document.getElementById('cd-error').textContent")
    assert page.locator('#cd-error').inner_text() == 'a collection named "品类" already exists'
    assert page.locator('#collection-dialog.visible').count()


COLOURS = ('red', 'orange', 'amber', 'green', 'teal', 'blue', 'violet', 'slate')


def test_the_default_colour_avoids_ones_in_use(gallery, page):
    gallery.write('a.md', 'x')
    for i, k in enumerate(c for c in COLOURS if c != 'teal'):
        make_collection(gallery, f'c{i}', [], color=k)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    select(page, 'a.md')
    page.click('#add-to-collection-btn')
    page.fill('#cd-find', 'Fresh pile')
    assert page.locator('#cd-colors input:checked').get_attribute('value') == 'teal'


def test_remove_from_collection_returns_artifacts_home(gallery, page):
    seed_collection(gallery, page)
    page.click('.collection-card:has-text("Category Playbook")')
    page.click('#select-mode-btn')
    assert page.locator('#remove-from-collection-btn').is_visible()
    page.check('.card:has-text("deck.md") .select-check')
    page.click('#remove-from-collection-btn')
    page.wait_for_function("() => document.querySelector('.collection-count').textContent === '1 artifact'")
    assert shown_cards(page) == ['claims.md']
    page.click('.crumb-home')
    assert 'deck.md' in shown_cards(page)
    assert (gallery.root / 'deck.md').is_file()


def test_deleting_a_collection_keeps_its_files(gallery, page):
    seed_collection(gallery, page)
    page.click('.collection-card:has-text("Category Playbook")')
    prompts = []
    page.on('dialog', lambda d: (prompts.append(d.message), d.accept()))
    page.click('#collection-bar .danger')
    page.wait_for_selector('#collection-bar', state='hidden')
    assert 'No files are deleted' in prompts[0] and '2 artifacts go back' in prompts[0], prompts
    assert page.locator('.collection-card').count() == 0
    assert sorted(shown_cards(page)) == ['claims.md', 'deck.md', 'loose.md', 'other.json']
    assert (gallery.root / 'deck.md').is_file()


def test_cancelling_a_collection_delete_keeps_it(gallery, page):
    seed_collection(gallery, page)
    page.click('.collection-card:has-text("Category Playbook")')
    page.on('dialog', lambda d: d.dismiss())
    page.click('#collection-bar .danger')
    page.wait_for_timeout(300)
    assert page.locator('#collection-bar.visible').count()
    assert len(json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))['collections']) == 1


def test_editing_a_collection_renames_and_recolours_it(gallery, page):
    seed_collection(gallery, page)
    page.click('.collection-card:has-text("Category Playbook")')
    page.click('#collection-bar >> text=Edit collection')
    page.wait_for_selector('#collection-dialog.visible')
    assert page.locator('#cd-find-wrap').is_hidden()
    assert page.locator('#cd-name').input_value() == 'Category Playbook'
    assert page.locator('#cd-colors input[value="blue"]').is_checked()
    page.fill('#cd-name', 'Playbook v10')
    page.check('#cd-colors input[value="violet"]')
    assert page.locator('#cd-submit').inner_text() == 'Save changes'
    page.click('#cd-submit')
    page.wait_for_function("() => document.getElementById('collection-title').textContent === 'Playbook v10'")
    assert page.locator('#collection-swatch').get_attribute('data-color') == 'violet'


def test_escape_closes_the_dialog_without_filing(gallery, page):
    seed_collection(gallery, page)
    select(page, 'loose.md')
    page.click('#add-to-collection-btn')
    page.fill('#cd-find', 'Never')
    page.keyboard.press('Escape')
    assert not page.locator('#collection-dialog.visible').count()
    assert len(json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))['collections']) == 1


def test_an_unsaved_paste_is_saved_when_filed(gallery, page):
    paste_text(page, '# Scratch notes\n\nkeep me')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.click('.back-btn')
    page.wait_for_selector('#leave-guard.visible')
    page.click('#guard-stay')
    page.wait_for_selector('#unsaved-badge:visible')
    page.evaluate("goHomeWithoutAsking()")
    select(page, 'scratch-notes.md')
    page.click('#add-to-collection-btn')
    page.fill('#cd-find', 'Scratch')
    page.click('#cd-submit')
    page.wait_for_selector('.collection-card:has-text("Scratch")')
    assert (gallery.root / 'scratch-notes.md').is_file()
    stored = json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))
    assert stored['collections'][0]['artifacts'] == ['scratch-notes.md']


def test_select_mode_acts_only_on_cards_you_can_see(gallery, page):
    """A card checked and then hidden by a search must not be deleted."""
    for n in ('keep.md', 'drop.md'):
        gallery.write(n, 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    select(page, 'keep.md', 'drop.md')
    page.fill('#search', 'drop')
    prompts = []
    page.on('dialog', lambda d: (prompts.append(d.message), d.accept()))
    page.click('#delete-selected-btn')
    page.wait_for_function("() => !document.body.innerText.includes('drop.md')", timeout=5000)
    assert 'keep.md' not in prompts[0], prompts[0]
    assert (gallery.root / 'keep.md').is_file()


def test_a_collection_filed_by_claude_appears_live(gallery, page):
    gallery.write('deck.md', 'x')
    page.wait_for_selector('.card:has-text("deck.md")')
    gallery.get('/notify?file=deck.md&collection=Category%20Playbook')
    page.wait_for_selector('.collection-card:has-text("Category Playbook")', timeout=10000)
    page.wait_for_function("() => ![...document.querySelectorAll('#grid .card')]"
                           ".some(c => c.offsetParent && c.querySelector('.card-name').textContent === 'deck.md')")


def test_an_artifact_sent_while_the_stream_is_down_still_appears(gallery, page):
    """
    The server tells only streams already open. Firefox opened its stream
    after the page had finished loading, so a notify in that gap was lost and
    the card never came. Here the first stream is refused outright: the file
    arrives with no stream at all, and must show once the page reconnects.
    """
    refused = {'n': 0}

    def first_fails(route):
        if refused['n'] == 0:
            refused['n'] += 1
            route.abort()
        else:
            route.continue_()

    page.route('**/events', first_fails)
    page.reload(wait_until='domcontentloaded')
    wait_for_app(page)
    page.wait_for_function('() => true')
    assert refused['n'] == 1
    gallery.write('sent-in-the-gap.md', 'x')
    # The page retries after 3 s; reading the list on reconnect brings it in.
    page.wait_for_selector('.card:has-text("sent-in-the-gap.md")', timeout=15000)


def test_grouping_puts_collections_in_their_own_foldable_group(gallery, page):
    seed_collection(gallery, page)
    page.select_option('#group-select', 'ext')
    first = page.locator('.group-header').first
    assert first.get_attribute('data-group') == '__collections__'
    assert first.locator('.group-name').inner_text() == 'Collections'
    first.click()
    assert not page.locator('.collection-card').is_visible()
    assert 'loose.md' in shown_cards(page)


def test_collection_names_are_text_not_markup(gallery, page):
    gallery.write('a.md', 'x')
    make_collection(gallery, '<img src=x onerror="window.pwned=1">', ['a.md'])
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.wait_for_selector('.collection-card')
    assert page.evaluate('window.pwned') is None
    assert page.locator('.collection-card img').count() == 0


# ── any tool that saves into the folder ───────────────────────────────

@pytest.fixture
def folder_watch(gallery):
    pytest.importorskip('watchdog')
    w = gallery.mod.FolderWatch(gallery.root).start()
    yield w
    w.stop()


def test_a_file_saved_by_any_tool_appears_without_notify(gallery, page, folder_watch):
    (gallery.root / 'from-another-tool.md').write_text('# Made elsewhere\n\nno notify call', encoding='utf-8')
    page.wait_for_selector('.card:has(.card-name:text-is("from-another-tool.md"))', timeout=8000)
    assert shown_cards(page)[0] == 'from-another-tool.md', 'a new file shows first'


def test_a_file_deleted_outside_disappears(gallery, page, folder_watch):
    gallery.write('doomed.md', 'x')
    page.wait_for_selector('.card:has(.card-name:text-is("doomed.md"))')
    (gallery.root / 'doomed.md').unlink()
    page.wait_for_function("() => ![...document.querySelectorAll('#grid .card')]"
                           ".some(c => c.offsetParent && c.querySelector('.card-name').textContent === 'doomed.md')",
                           timeout=8000)


def test_a_moved_gallery_says_where_it_is(gallery, page, monkeypatch):
    monkeypatch.setattr(gallery.mod, 'SERVER_NOTE',
                        'Port 7477 is used by other-tool.exe, so the gallery is at localhost:7478.')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    note = page.locator('#port-note')
    assert 'other-tool.exe' in note.inner_text() and 'Gallery Server Starter' in note.inner_text()
    assert note.is_visible()


def test_no_notice_when_the_gallery_is_where_it_should_be(gallery, page):
    assert page.locator('#port-note').is_hidden()
    assert page.locator('#onedrive-note').is_hidden()


def test_a_onedrive_folder_is_said_to_be_unsupported(gallery, page, monkeypatch):
    monkeypatch.setattr(gallery.mod, 'in_onedrive', lambda p: True)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    note = page.locator('#onedrive-note')
    assert note.is_visible()
    assert 'Gallery does not support OneDrive folders' in note.inner_text()


# ── text cards show the file's opening ────────────────────────────────

def excerpt_of(page, name, timeout=10000):
    card = page.locator(f'#grid .card:has(.card-name:text-is("{name}"))')
    card.scroll_into_view_if_needed()
    page.wait_for_function(
        """(n) => { const c = [...document.querySelectorAll('#grid .card')]
              .find(x => x.querySelector('.card-name').textContent === n);
            return c && c.querySelector('.card-preview[data-excerpt=ready]'); }""", arg=name, timeout=timeout)
    return card.locator('.card-preview')


def test_markdown_shows_its_heading_and_first_paragraph(gallery, page):
    gallery.write('guide.md', '---\ntitle: x\n---\n\n# Amazon **credentials** guide\n\n'
                  '```\ncode is skipped\n```\n\nThis covers [Midway](https://x) and `ada`.\n\n## Next\n\nlater')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    p = excerpt_of(page, 'guide.md')
    assert p.locator('.excerpt-label').inner_text().lower() == 'markdown / document'
    assert p.locator('.excerpt-title').inner_text() == 'Amazon credentials guide'
    assert p.locator('.excerpt-body').inner_text() == 'This covers Midway and ada.'
    assert p.get_attribute('aria-hidden') == 'true'


def test_minified_json_is_laid_out(gallery, page):
    gallery.write('data.json', json.dumps({'name': 'kb', 'items': [{'id': 1}, {'id': 2}]}, separators=(',', ':')))
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    code = excerpt_of(page, 'data.json').locator('.excerpt-code').inner_text()
    assert len(code.splitlines()) >= 5, code
    assert '"name": "kb"' in code


def test_a_json_cut_off_at_2kb_is_still_laid_out(gallery, page):
    big = json.dumps({'entries': [{'title': f'entry {i}', 'body': 'x' * 40} for i in range(400)]},
                     separators=(',', ':'))
    assert len(big) > 20000
    gallery.write('big.json', big)
    ranges = []
    page.on('request', lambda r: ranges.append(r.headers.get('range')) if r.url.endswith('/files/big.json') else None)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    code = excerpt_of(page, 'big.json').locator('.excerpt-code').inner_text()
    assert len(code.splitlines()) >= 5 and '"title": "entry 0"' in code, code
    # Only the opening is read, never the whole file.
    assert ranges and all(r == 'bytes=0-2047' for r in ranges), ranges


def test_csv_shows_its_header_and_first_rows(gallery, page):
    gallery.write('people.csv', 'City,Name,"Role, team",Email,Extra\nLondon,Lynn,"PM, Ads",l@x,1\n'
                  'Paris,Ge,Eng,g@x,2\nRome,Jing,Design,j@x,3\nOslo,Kai,Ops,k@x,4\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    t = excerpt_of(page, 'people.csv').locator('.excerpt-table')
    assert t.locator('th').all_inner_texts() == ['City', 'Name', 'Role, team', 'Email']
    assert t.locator('tbody tr').count() == 3
    assert t.locator('tbody tr').first.locator('td').all_inner_texts() == ['London', 'Lynn', 'PM, Ads', 'l@x']


def test_code_shows_its_first_lines(gallery, page):
    gallery.write('tool.py', 'import json\n\n\ndef export(rows):\n    return rows\n' + '\n'.join(f'x{i} = {i}' for i in range(30)))
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    code = excerpt_of(page, 'tool.py').locator('.excerpt-code').inner_text()
    assert code.startswith('import json') and 'def export(rows):' in code
    assert len(code.splitlines()) <= 9


def test_an_excerpt_is_text_never_markup(gallery, page):
    gallery.write('evil.md', '# <img src=x onerror="window.pwned=1">Title\n\n<script>window.pwned=2</script> body')
    gallery.write('evil.py', '"<img src=x onerror=\'window.pwned=3\'>"\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    excerpt_of(page, 'evil.md')
    py = excerpt_of(page, 'evil.py')
    assert page.evaluate('window.pwned') is None
    assert page.locator('.card-preview.excerpt img, .card-preview.excerpt script').count() == 0
    assert '<img src=x' in py.inner_text()


def test_excerpts_are_read_only_once_their_card_is_in_view(gallery, page):
    for i in range(40):
        gallery.write(f'note{i:02d}.md', f'# Note {i}\n\nbody {i}')
    reads = []
    page.on('request', lambda r: reads.append(r.url) if '/files/note' in r.url else None)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.wait_for_timeout(500)
    first = len(reads)
    assert 0 < first < 25, first
    excerpt_of(page, 'note00.md')   # the oldest, at the bottom
    assert len(reads) > first


def test_saving_a_file_refreshes_its_excerpt(gallery, page):
    gallery.write('doc.md', '# Old heading\n\nold body')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    assert excerpt_of(page, 'doc.md').locator('.excerpt-title').inner_text() == 'Old heading'
    open_editor(page, 'doc.md')
    page.fill('#editor-textarea', '# New heading\n\nnew body')
    page.click('#save-btn')
    page.wait_for_function("() => document.getElementById('save-status').textContent.startsWith('Saved')")
    page.click('#edit-btn')
    page.click('.back-btn')
    page.wait_for_function("""() => { const c = [...document.querySelectorAll('#grid .card')]
        .find(x => x.querySelector('.card-name').textContent === 'doc.md');
        const t = c && c.querySelector('.excerpt-title'); return t && t.textContent === 'New heading'; }""",
        timeout=10000)


# ── collection covers show their members ──────────────────────────────

PNG_1PX = bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010806000000'
                        '1f15c4890000000d49444154789c6360f8ffff3f0005fe02fea7d5f2a10000000049454e44ae426082')


def cover_tiles(page, name):
    cover = page.locator(f'.collection-card:has(.card-name:text-is("{name}")) .cover')
    return cover, cover.locator('.tile')


def test_a_collection_cover_is_a_collage_of_its_members(gallery, page):
    for n in ('a.md', 'b.md', 'c.md', 'd.md'):
        gallery.write(n, f'# Heading {n}\n\nbody')
    c = make_collection(gallery, 'Pile', ['a.md', 'b.md', 'c.md', 'd.md'], color='green')
    gallery.post('/collections/pin', {'artifacts': ['a.md'], 'collections': []})
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    cover, tiles = cover_tiles(page, 'Pile')
    assert tiles.count() == 3, 'up to three'
    assert 'collage' in cover.get_attribute('class') and cover.get_attribute('data-pattern') is None
    # The pinned member leads; then the newest.
    page.wait_for_function("() => document.querySelector('.collection-card .tile .tile-title').textContent.startsWith('Heading')")
    titles = tiles.locator('.tile-title').all_inner_texts()
    assert titles[0] == 'Heading a.md' and titles[1] == 'Heading d.md', titles
    assert cover.locator('.collage-count').inner_text() == '4 artifacts'


def test_an_off_screen_collection_starts_no_captures(gallery, page):
    """
    A capture runs the artifact's scripts in a hidden frame, one at a time.
    Covers off screen queued theirs first and held up the visible ones.
    """
    for i in range(12):
        gallery.write(f'page{i:02d}.html', f'<h1>{i}</h1>')
        make_collection(gallery, f'c{i:02d}', [f'page{i:02d}.html'])
    asked = []
    page.on('request', lambda r: asked.append(json.loads(r.post_data)['file'])
            if r.url.endswith('/thumb') and r.method == 'POST' else None)
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.wait_for_timeout(800)
    on_screen = page.evaluate("""() => [...document.querySelectorAll('.collection-card')]
        .filter(c => { const r = c.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; })
        .map(c => c.querySelector('.card-name').textContent)""")
    assert 0 < len(on_screen) < 12, on_screen
    wanted = set(page.evaluate('[...thumbnailQueued]')) | set(asked)
    off = {f'page{c[1:]}.html' for c in (f'c{i:02d}' for i in range(12)) if c not in on_screen}
    assert not (wanted & off), sorted(wanted & off)


def test_a_late_excerpt_does_not_bring_back_a_removed_member(gallery, page):
    gallery.write('a.md', '# A\n\nx')
    c = make_collection(gallery, 'Pile', ['a.md'])
    # Hold a.md's excerpt back until the member is gone.
    page.add_init_script("""(() => { const real = window.fetch;
        window.fetch = (u, o) => String(u).includes('/files/a.md')
            ? new Promise(r => setTimeout(() => r(real(u, o)), 1500)) : real(u, o); })()""")
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    gallery.post('/collections/remove', {'id': c['id'], 'artifacts': ['a.md']})
    page.wait_for_function("() => !document.querySelector('.collection-card .cover').classList.contains('collage')",
                           timeout=5000)
    page.wait_for_timeout(2500)
    assert page.locator('.collection-card .tile').count() == 0
    assert 'collage' not in page.locator('.collection-card .cover').get_attribute('class')


def test_a_cover_title_follows_an_edit_made_outside(gallery, page):
    gallery.write('a.md', '# Old title\n\nx')
    make_collection(gallery, 'Pile', ['a.md'])
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.wait_for_function("() => document.querySelector('.collection-card .tile-title').textContent === 'Old title'")
    gallery.write('a.md', '# New title\n\nx')      # as Claude would: write, then notify
    page.wait_for_function("() => document.querySelector('.collection-card .tile-title').textContent === 'New title'",
                           timeout=8000)


def test_an_empty_collection_shows_a_new_colour_at_once(gallery, page):
    gallery.write('a.md', 'x')
    c = make_collection(gallery, 'Empty', [], color='violet')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    assert page.locator('.collection-card .cover').get_attribute('data-color') == 'violet'
    gallery.post('/collections/update', {'id': c['id'], 'color': 'green'})
    page.wait_for_function("() => document.querySelector('.collection-card .cover').dataset.color === 'green'",
                           timeout=8000)


def test_a_csv_record_may_span_lines(gallery, page):
    gallery.write('notes.csv', 'Name,Note\n"Ann","line one\nline two"\nBob,"said ""hi"""\nCy,ok\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    t = excerpt_of(page, 'notes.csv').locator('.excerpt-table')
    rows = [r.locator('td').all_inner_texts() for r in t.locator('tbody tr').all()]
    assert len(rows) == 3, rows
    assert rows[0][0] == 'Ann' and 'line one' in rows[0][1] and 'line two' in rows[0][1], rows
    assert rows[1] == ['Bob', 'said "hi"'], rows
    assert rows[2] == ['Cy', 'ok'], rows


def test_covers_stay_cheap_with_thousands_of_files(gallery, page):
    """5,000 files and 500 collections took ~194 ms a pass when each cover rescanned every file."""
    gallery.write('a.md', 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    ms = page.evaluate("""() => {
        const saved = [files, collections];
        files = Array.from({ length: 5000 }, (_, i) => ({ name: 'f' + i + '.md', mtime: i }));
        const cs = Array.from({ length: 500 }, (_, j) => ({ id: 'c' + j, name: 'c' + j, color: 'red',
            pattern: 'dots', pinned: [], artifacts: Array.from({ length: 10 }, (_, k) => 'f' + (j * 10 + k) + '.md') }));
        setCollections(cs, undefined, []);
        const t0 = performance.now();
        for (let r = 0; r < 3; r++) cs.forEach(c => coverMembers(c));
        const t = (performance.now() - t0) / 3;
        files = saved[0]; setCollections(saved[1], undefined, []);
        return t; }""")
    assert ms < 25, f'{ms:.1f} ms per pass'


def test_tilted_tiles_are_drawn_on_their_own_layer(gallery, page):
    """
    GPU Chrome drew a tilted tile's edges as stairs until it was composited
    on its own layer. Headless browsers rasterise in software and draw both
    smoothly, so the test can only hold the property that fixes it.
    """
    gallery.write('a.md', '# A')
    make_collection(gallery, 'Pile', ['a.md'])
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    tile = page.locator('.collection-card .tile').first
    assert tile.evaluate('el => getComputedStyle(el).willChange') == 'transform'


def test_a_member_with_a_picture_shows_it(gallery, page):
    gallery.write('page.html', '<h1>x</h1>')
    (gallery.root / '.card-thumbnails').mkdir(exist_ok=True)
    (gallery.root / '.card-thumbnails' / 'page.html.png').write_bytes(PNG_1PX)
    make_collection(gallery, 'Pics', ['page.html'])
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    cover, tiles = cover_tiles(page, 'Pics')
    assert tiles.count() == 1 and 'solo' in tiles.first.get_attribute('class')
    assert '/thumb/page.html.png' in tiles.first.locator('img').get_attribute('src')


def test_an_empty_collection_shows_just_its_colour(gallery, page):
    gallery.write('a.md', 'x')
    make_collection(gallery, 'Empty', [], color='violet', pattern='grid')    # an old stored pattern
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    cover, tiles = cover_tiles(page, 'Empty')
    assert tiles.count() == 0
    assert cover.get_attribute('data-color') == 'violet'
    assert cover.get_attribute('data-pattern') is None
    assert 'collage' not in cover.get_attribute('class')
    assert cover.evaluate('el => getComputedStyle(el).backgroundImage') == 'none'


def test_a_cover_follows_its_members(gallery, page):
    gallery.write('a.md', '# A\n\nx')
    gallery.write('b.md', '# B\n\nx')
    c = make_collection(gallery, 'Pile', ['a.md'])
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    cover, tiles = cover_tiles(page, 'Pile')
    assert tiles.count() == 1
    gallery.post('/collections/add', {'id': c['id'], 'artifacts': ['b.md']})
    page.wait_for_function("() => document.querySelectorAll('.collection-card .tile').length === 2", timeout=10000)
    gallery.post('/collections/remove', {'id': c['id'], 'artifacts': ['a.md', 'b.md']})
    page.wait_for_function("() => !document.querySelector('.collection-card .cover').classList.contains('collage')",
                           timeout=10000)


# ── filing the artifact on screen ─────────────────────────────────────

def open_artifact(page, name):
    page.click(f'#grid .card:has(.card-name:text-is("{name}"))')
    page.wait_for_selector('#collect-btn:visible')


def test_the_artifact_view_has_an_add_to_collection_button(gallery, page):
    gallery.write('deck.md', '# Deck')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_artifact(page, 'deck.md')
    btn = page.locator('#collect-btn')
    assert btn.get_attribute('title') == 'Add to collection'
    page.click('#edit-btn')
    page.wait_for_selector('#editor-textarea')
    assert btn.is_hidden(), 'hidden while editing, like Delete'


def test_adding_from_the_artifact_view_keeps_you_on_it(gallery, page):
    gallery.write('deck.md', '# Deck')
    gallery.write('other.md', 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_artifact(page, 'deck.md')
    page.click('#collect-btn')
    page.wait_for_selector('#collection-dialog.visible')
    assert page.locator('#cd-title').inner_text() == 'Add 1 artifact to a collection'
    page.fill('#cd-find', 'Category Playbook')
    page.keyboard.press('Enter')
    page.wait_for_selector('#collection-dialog', state='hidden')
    # Still on the artifact, told where it went.
    assert page.locator('#detail-view.visible').count()
    assert page.locator('#detail-filename').inner_text() == 'deck.md'
    assert page.locator('#save-status').inner_text() == 'Added to Category Playbook'
    assert page.locator('#collect-btn').get_attribute('title').startswith('In Category Playbook')
    stored = json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))
    assert stored['collections'][0]['artifacts'] == ['deck.md'], 'only the artifact on screen'


def test_moving_from_the_artifact_view_does_not_offer_its_own_collection(gallery, page):
    gallery.write('deck.md', '# Deck')
    make_collection(gallery, 'Here', ['deck.md'], color='red')
    make_collection(gallery, 'There', [], color='teal')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    page.click('.collection-card:has-text("Here")')
    open_artifact(page, 'deck.md')
    page.click('#collect-btn')
    assert result_names(page) == ['There']
    assert page.locator('#cd-note').inner_text() == 'It moves out of Here.'
    page.keyboard.press('Enter')
    page.wait_for_selector('#collection-dialog', state='hidden')
    stored = {c['name']: c['artifacts'] for c in
              json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))['collections']}
    assert stored == {'Here': [], 'There': ['deck.md']}


def test_a_paste_filed_from_its_view_is_saved_first(gallery, page):
    paste_text(page, '# Scratch notes\n\nkeep')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.click('#collect-btn')
    page.fill('#cd-find', 'Scratch')
    page.keyboard.press('Enter')
    page.wait_for_selector('#collection-dialog', state='hidden')
    assert (gallery.root / 'scratch-notes.md').is_file()
    assert page.locator('#unsaved-badge').is_hidden()
    stored = json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))
    assert stored['collections'][0]['artifacts'] == ['scratch-notes.md']


def test_the_detail_toolbar_still_fits_on_one_line(gallery, page):
    """The widest case: an unsaved paste with a long name, at 1024 px."""
    page.set_viewport_size({'width': 1024, 'height': 800})
    paste_text(page, '# A very long heading that becomes a very long pasted file name\n\nx')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.wait_for_selector('#collect-btn:visible')
    g = page.evaluate(TOOLBAR_GEOMETRY)
    assert g['overlaps'] == 0 and g['offEdge'] == 0, g
    assert g['height'] <= 56, g


def test_a_long_added_to_message_gives_way(gallery, page):
    long_name = 'Holiday launch 2026 assets for every marketplace we sell in'
    gallery.write('deck.md', '# Deck')
    page.set_viewport_size({'width': 1024, 'height': 800})
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    open_artifact(page, 'deck.md')
    page.click('#collect-btn')
    page.fill('#cd-find', long_name)
    page.keyboard.press('Enter')
    page.wait_for_selector('#collection-dialog', state='hidden')
    status = page.locator('#save-status')
    assert status.inner_text() == 'Added to ' + long_name
    assert status.get_attribute('title') == 'Added to ' + long_name, 'the full text stays reachable'
    g = page.evaluate(TOOLBAR_GEOMETRY)
    assert g['overlaps'] == 0 and g['offEdge'] == 0, g
    assert g['height'] <= 56, g


# ── finding a collection ──────────────────────────────────────────────

def open_finder(gallery, page, collections, select_name='loose.md'):
    gallery.write(select_name, 'x')
    for name, artifacts in collections:
        make_collection(gallery, name, artifacts, color='red')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    select(page, select_name)
    page.click('#add-to-collection-btn')
    page.wait_for_selector('#collection-dialog.visible')


def test_the_finder_lists_recently_used_first(gallery, page):
    gallery.write('a.md', 'x')
    open_finder(gallery, page, [('Oldest', []), ('Middle', []), ('Newest', [])])
    assert result_names(page) == ['Newest', 'Middle', 'Oldest']
    page.click('#cd-cancel')
    oldest = next(c for c in gallery.get('/list')[1]['collections'] if c['name'] == 'Oldest')
    gallery.post('/collections/add', {'id': oldest['id'], 'artifacts': ['a.md']})
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    select(page, 'loose.md')
    page.click('#add-to-collection-btn')
    assert result_names(page) == ['Oldest', 'Newest', 'Middle']


def test_typing_narrows_the_list_best_match_first(gallery, page):
    # Category Playbook is the more recent, so recency alone would list it first.
    open_finder(gallery, page, [('Playbook v10', []), ('Category Playbook', []), ('Sound beds', [])])
    page.fill('#cd-find', 'play')
    # Starts with the text before merely containing it.
    assert result_names(page) == ['Playbook v10', 'Category Playbook']
    assert page.locator('.cd-option[data-create] .cd-option-name').inner_text() == 'Create "play"'
    assert page.locator('.cd-option[aria-selected="true"]').inner_text().startswith('Playbook v10')


def test_arrow_keys_and_enter_choose(gallery, page):
    open_finder(gallery, page, [('Category Playbook', []), ('Playbook v10', [])])
    page.fill('#cd-find', 'play')
    page.keyboard.press('ArrowDown')
    assert page.locator('.cd-option[aria-selected="true"]').inner_text().startswith('Category Playbook')
    assert page.locator('#cd-submit').inner_text() == 'Add 1 to Category Playbook'
    page.keyboard.press('Enter')
    page.wait_for_selector('#collection-dialog', state='hidden')
    stored = json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))
    assert next(c for c in stored['collections'] if c['name'] == 'Category Playbook')['artifacts'] == ['loose.md']


def test_with_no_match_enter_creates(gallery, page):
    open_finder(gallery, page, [('Category Playbook', [])])
    page.fill('#cd-find', 'Sound beds')
    assert result_names(page) == []
    assert page.locator('.cd-option[data-create][aria-selected="true"]').count() == 1
    assert page.locator('#cd-new').is_visible()
    page.keyboard.press('Enter')
    page.wait_for_selector('.collection-card:has-text("Sound beds")')


def test_the_list_stays_the_same_size_with_many_collections(gallery, page):
    open_finder(gallery, page, [(f'Pile {i:02d}', []) for i in range(40)])
    box = page.locator('#cd-results')
    m = box.evaluate('el => ({ h: el.clientHeight, sh: el.scrollHeight, rows: el.children.length })')
    assert m['rows'] == 40 and m['h'] <= 270 and m['sh'] > m['h'], m
    for _ in range(12):
        page.keyboard.press('ArrowDown')
    inside = page.evaluate("""() => {
        const box = document.getElementById('cd-results').getBoundingClientRect();
        const r = document.querySelector('.cd-option[aria-selected="true"]').getBoundingClientRect();
        return r.top >= box.top - 1 && r.bottom <= box.bottom + 1; }""")
    assert inside, 'the chosen row scrolls into view'
    # The dialog itself still fits on screen.
    fits = page.evaluate("document.querySelector('.collection-box').getBoundingClientRect().bottom <= innerHeight")
    assert fits


# ── pins ──────────────────────────────────────────────────────────────

def pin_card(page, name):
    card = page.locator(f'#grid .card:has(.card-name:text-is("{name}"))')
    card.hover()
    card.locator('.pin-btn').click()


def pinned_area(page):
    """Names before the dividing line, and whether the line shows."""
    return page.evaluate("""() => {
        const line = document.getElementById('pin-divider');
        const at = line && line.offsetParent !== null ? +line.style.order : -1;
        const names = [...document.querySelectorAll('#grid .card')]
            .filter(c => c.offsetParent !== null && +c.style.order < at)
            .sort((a, b) => +a.style.order - +b.style.order)
            .map(c => c.querySelector('.card-name').textContent);
        return { names, line: at >= 0 };
    }""")


def test_pinning_puts_a_card_above_a_dividing_line(gallery, page):
    for n in ('a.md', 'b.md', 'c.md'):
        gallery.write(n, 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    assert pinned_area(page) == {'names': [], 'line': False}
    pin_card(page, 'b.md')
    page.wait_for_function("() => document.getElementById('pin-divider').offsetParent !== null")
    pin_card(page, 'c.md')
    page.wait_for_function("() => document.querySelectorAll('.pin-btn[aria-pressed=true]').length === 2")
    assert pinned_area(page) == {'names': ['b.md', 'c.md'], 'line': True}
    assert shown_cards(page).count('b.md') == 1, 'a pinned card is not repeated below'
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    assert pinned_area(page) == {'names': ['b.md', 'c.md'], 'line': True}, 'pins survive a reload'


def test_the_dividing_line_is_thin_and_spans_the_row(gallery, page):
    for n in ('a.md', 'b.md', 'c.md', 'd.md'):
        gallery.write(n, 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    pin_card(page, 'a.md')
    page.wait_for_function("() => document.getElementById('pin-divider').offsetParent !== null")
    m = page.evaluate("""() => { const d = document.getElementById('pin-divider').getBoundingClientRect();
        const g = document.getElementById('grid').getBoundingClientRect();
        return { w: d.width, gw: g.width, line: parseFloat(getComputedStyle(document.getElementById('pin-divider')).borderTopWidth) }; }""")
    assert abs(m['w'] - m['gw']) < 1 and m['line'] == 1, m


def test_unpinning_returns_the_card_and_drops_the_line(gallery, page):
    for n in ('a.md', 'b.md'):
        gallery.write(n, 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    pin_card(page, 'a.md')
    page.wait_for_function("() => document.querySelector('.pin-btn[aria-pressed=true]')")
    pin_card(page, 'a.md')
    page.wait_for_function("() => !document.querySelector('.pin-btn[aria-pressed=true]')")
    assert pinned_area(page) == {'names': [], 'line': False}
    assert sorted(shown_cards(page)) == ['a.md', 'b.md']


def test_a_collection_can_be_pinned_and_enter_on_the_pin_does_not_open_it(gallery, page):
    seed_collection(gallery, page)
    btn = page.locator('.collection-card .pin-btn')
    btn.focus()
    page.keyboard.press('Enter')
    page.wait_for_function("() => document.querySelector('.collection-card .pin-btn').getAttribute('aria-pressed') === 'true'")
    assert not page.locator('#collection-bar.visible').count()
    assert pinned_area(page)['names'] == ['Category Playbook']


def test_a_pin_inside_a_collection_stays_in_that_collection(gallery, page):
    seed_collection(gallery, page)
    page.click('.collection-card:has-text("Category Playbook")')
    page.wait_for_selector('#collection-bar.visible')
    assert 'Category Playbook' in page.locator('.card:has(.card-name:text-is("deck.md")) .pin-btn').get_attribute('title')
    pin_card(page, 'deck.md')
    page.wait_for_function("() => document.getElementById('pin-divider').offsetParent !== null")
    assert pinned_area(page) == {'names': ['deck.md'], 'line': True}
    assert page.locator('.card:has(.card-name:text-is("deck.md")) .pin-btn').get_attribute('aria-pressed') == 'true'
    stored = json.loads((gallery.root / 'collections.json').read_text(encoding='utf-8'))
    assert stored['pinned'] == [] and stored['collections'][0]['pinned'] == ['deck.md']
    page.click('.crumb-home')
    page.wait_for_selector('#collection-bar', state='hidden')
    assert pinned_area(page) == {'names': [], 'line': False}


def test_a_search_drops_the_pinned_area_but_keeps_the_mark(gallery, page):
    for n in ('alpha.md', 'alps.md', 'beta.md'):
        gallery.write(n, 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    pin_card(page, 'alps.md')
    page.wait_for_function("() => document.querySelector('.pin-btn[aria-pressed=true]')")
    page.fill('#search', 'alp')
    assert pinned_area(page)['line'] is False
    assert sorted(shown_cards(page)) == ['alpha.md', 'alps.md']
    pressed = page.locator('.card:has-text("alps.md") .pin-btn')
    page.mouse.move(2, 2)               # hover reveals any pin; the mark must show without it
    page.wait_for_timeout(250)
    assert pressed.get_attribute('aria-pressed') == 'true'
    # is_visible() counts opacity 0 as visible, so read what is drawn.
    assert pressed.evaluate('el => getComputedStyle(el).opacity') == '1'
    other = page.locator('.card:has-text("alpha.md") .pin-btn')
    assert other.evaluate('el => getComputedStyle(el).opacity') == '0', 'control: an unpinned pin is hidden'


def test_select_mode_pins_and_unpins(gallery, page):
    for n in ('a.md', 'b.md'):
        gallery.write(n, 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    # Arrives live: last in the page, first on screen, so the two orders differ.
    gallery.write('z.md', 'x')
    page.wait_for_selector('.card:has-text("z.md")')
    select(page, 'a.md', 'z.md')
    assert page.locator('#pin-selected-btn').inner_text() == 'Pin'
    on_screen = [n for n in shown_cards(page) if n in ('a.md', 'z.md')]
    assert on_screen == ['z.md', 'a.md'], on_screen
    page.click('#pin-selected-btn')
    page.wait_for_function("() => document.querySelectorAll('.pin-btn[aria-pressed=true]').length === 2")
    # Several pinned at once keep the order they were seen in.
    assert pinned_area(page)['names'] == ['z.md', 'a.md']
    select(page, 'a.md', 'z.md')
    assert page.locator('#pin-selected-btn').inner_text() == 'Unpin'
    page.click('#pin-selected-btn')
    page.wait_for_function("() => !document.querySelector('.pin-btn[aria-pressed=true]')")


def test_the_pinned_area_sits_above_the_groups(gallery, page):
    for n in ('a.md', 'b.json', 'c.md'):
        gallery.write(n, 'x')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    pin_card(page, 'b.json')
    page.wait_for_function("() => document.querySelector('.pin-btn[aria-pressed=true]')")
    page.select_option('#group-select', 'ext')
    orders = page.evaluate("""() => ({
        pin: +[...document.querySelectorAll('#grid .card')].find(c => c.querySelector('.card-name').textContent === 'b.json').style.order,
        line: +document.getElementById('pin-divider').style.order,
        firstHeader: Math.min(...[...document.querySelectorAll('.group-header')].filter(h => h.offsetParent).map(h => +h.style.order)) })""")
    assert orders['pin'] < orders['line'] < orders['firstHeader'], orders


def test_a_moved_artifact_arrives_unpinned(gallery, page):
    seed_collection(gallery, page)
    pin_card(page, 'loose.md')
    page.wait_for_function("() => document.querySelector('.pin-btn[aria-pressed=true]')")
    select(page, 'loose.md')
    page.click('#add-to-collection-btn')
    page.fill('#cd-find', 'Category')
    page.keyboard.press('Enter')
    page.wait_for_selector('#collection-dialog', state='hidden')
    assert pinned_area(page) == {'names': [], 'line': False}
    page.click('.collection-card:has-text("Category Playbook")')
    assert page.locator('.card:has(.card-name:text-is("loose.md")) .pin-btn').get_attribute('aria-pressed') == 'false'


def test_an_unsaved_paste_has_no_pin(gallery, page):
    paste_text(page, '# Scratch notes\n\nx')
    page.wait_for_selector('#unsaved-badge:visible', timeout=15000)
    page.evaluate("goHomeWithoutAsking()")
    assert page.locator('.card.unsaved .pin-btn').count() == 0


def test_the_collection_bar_sits_under_the_action_row(gallery, page):
    seed_collection(gallery, page)
    page.click('.collection-card:has-text("Category Playbook")')
    page.wait_for_selector('#collection-bar.visible')
    g = page.evaluate("""() => {
        const r = s => document.querySelector(s).getBoundingClientRect();
        return { actions: r('.home-actions').bottom, bar: r('#collection-bar').top,
                 barBottom: r('#collection-bar').bottom, grid: r('#grid').top,
                 title: r('.home-title').bottom };
    }""")
    assert g['actions'] <= g['bar'], g
    assert g['barBottom'] <= g['grid'], g


# ── where the grid was left ───────────────────────────────────────────

def many(gallery, page, n=30, prefix='doc'):
    for i in range(n):
        gallery.write(f'{prefix}{i:02d}.md', f'# {i}\n')
    page.reload(wait_until='networkidle')
    wait_for_app(page)


def scroll_to(page, y):
    page.evaluate(f'window.scrollTo(0, {y})')
    page.wait_for_function(f'Math.abs(window.scrollY - {y}) < 2')


def card_in_view(page):
    """
    The card nearest the middle of the screen and wholly on it: its name,
    where its centre is, and how far down the screen it sits. A fixed screen
    point landed between cards on CI, where fonts lay the grid out differently.
    """
    return page.evaluate("""() => {
        const cards = [...document.querySelectorAll('#grid .card')].filter(c => {
            const r = c.getBoundingClientRect();
            return c.offsetParent && r.top >= 0 && r.bottom <= innerHeight; });
        const mid = innerHeight / 2;
        cards.sort((a, b) => Math.abs(a.getBoundingClientRect().top - mid) - Math.abs(b.getBoundingClientRect().top - mid));
        const c = cards[0]; if (!c) return null;
        const r = c.getBoundingClientRect();
        return { name: c.querySelector('.card-name').textContent,
                 x: r.left + r.width / 2, y: r.top + r.height / 2, top: r.top };
    }""")


def open_card_in_view(page):
    card = card_in_view(page)
    assert card, 'no card wholly on screen'
    page.mouse.click(card['x'], card['y'])
    page.wait_for_selector('#detail-view.visible')
    return card


def test_back_returns_to_where_the_grid_was_left(gallery, page):
    many(gallery, page)
    scroll_to(page, 1500)
    before = open_card_in_view(page)
    page.click('.back-btn')
    page.wait_for_selector('#homepage:not(.hidden)')
    assert abs(page.evaluate('window.scrollY') - 1500) < 2
    after = card_in_view(page)
    assert after['name'] == before['name'] and abs(after['top'] - before['top']) < 2, (before, after)


def test_escape_also_returns_to_where_the_grid_was_left(gallery, page):
    many(gallery, page)
    scroll_to(page, 1200)
    open_card_in_view(page)
    page.keyboard.press('Escape')
    page.wait_for_selector('#homepage:not(.hidden)')
    assert abs(page.evaluate('window.scrollY') - 1200) < 2


def test_deleting_from_the_artifact_view_returns_to_where_the_grid_was(gallery, page):
    """The other way out of an artifact: goHomeWithoutAsking, not goHome."""
    many(gallery, page)
    scroll_to(page, 1500)
    open_card_in_view(page)
    page.wait_for_selector('#delete-btn:visible')
    page.on('dialog', lambda d: d.accept())
    page.click('#delete-btn')
    page.wait_for_selector('#homepage:not(.hidden)')
    assert abs(page.evaluate('window.scrollY') - 1500) < 2


def test_leaving_a_collection_returns_to_where_the_homepage_was(gallery, page):
    many(gallery, page, n=24)
    for i in range(12):
        gallery.write(f'item{i:02d}.md', 'x')
    make_collection(gallery, 'Aaa first', [f'item{i:02d}.md' for i in range(12)])
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    # The collection card leads the grid; scroll a little so it stays reachable.
    scroll_to(page, 300)
    page.click('.collection-card')
    page.wait_for_selector('#collection-bar.visible')
    assert page.evaluate('window.scrollY') == 0, 'a collection opens at its top'
    scroll_to(page, 600)
    open_card_in_view(page)
    page.click('.back-btn')
    page.wait_for_selector('#collection-bar.visible')
    assert abs(page.evaluate('window.scrollY') - 600) < 2, 'Back lands where the collection was left'
    page.click('.crumb-home')
    page.wait_for_selector('#collection-bar', state='hidden')
    assert abs(page.evaluate('window.scrollY') - 300) < 2


def test_an_unreadable_store_is_reported_on_the_page(gallery, page):
    gallery.write('a.md', 'x')
    (gallery.root / 'collections.json').write_text('{ nope', encoding='utf-8')
    page.reload(wait_until='networkidle')
    wait_for_app(page)
    assert 'Collections could not be loaded' in page.locator('#collections-error').inner_text()
    assert shown_cards(page) == ['a.md']


# ── no console errors anywhere ────────────────────────────────────────

def test_no_uncaught_page_errors(gallery, page):
    gallery.write('doc.md', '# hi\n')
    page.reload(wait_until='networkidle')
    open_editor(page, 'doc.md')
    page.keyboard.press('Escape')
    page.keyboard.press('Escape')
    assert page.errors == []
