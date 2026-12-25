import re
import shutil
import subprocess
import pytest


@pytest.mark.asyncio
async def test_dashboard_script_executes_without_snapshots(owner):
    if not shutil.which('node'):
        pytest.skip('Node.js is needed for template JavaScript checks')
    html = (await owner.get('/dashboard')).text
    script = next(text for text in re.findall(r'<script>(.*?)</script>', html, re.S) if 'function dashboard()' in text)
    harness = "const document = {addEventListener() {}};\n" + script + "\nconst d = dashboard(); if (d.motohoursDisplay !== '—' || d.latest !== null) throw Error('Invalid empty state');"
    result = subprocess.run(['node', '-e', harness], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
async def test_dashboard_pull_refresh(owner):
    if not shutil.which('node'):
        pytest.skip('Node.js is needed for template JavaScript checks')
    html = (await owner.get('/dashboard')).text
    url = re.search(r'<script src="(/static/pull-refresh\.js\?v=[a-f0-9]+)"', html)[1]
    gesture = (await owner.get(url)).text
    page = next(s for s in re.findall(r'<script>(.*?)</script>', html, re.S) if 'function dashboard()' in s)
    harness = """
        import assert from 'node:assert/strict';
        const window = {enablePullRefresh, scrollY: 0};
        const navigator = {maxTouchPoints: 0};
        const media = {matches: false, addEventListener(_, handler) { this.change = handler; }};
        const matchMedia = () => media;
        const handlers = {};
        const document = {
            documentElement: {classList: {toggle() {}}},
            querySelector: () => null,
            addEventListener(type, fn) { handlers[type] = fn; },
            removeEventListener(type) { delete handlers[type]; },
        };
        const target = {closest: () => null};
        const start = () => handlers.touchstart({target, touches: [{clientX: 0, clientY: 100}]});
        const move = (dy, dx = 0, cancelable = true) => {
            let blocked = false;
            handlers.touchmove?.({cancelable, preventDefault() { blocked = true; },
                                  touches: [{clientX: dx, clientY: 100 + dy}]});
            return blocked;
        };
        const calls = [], errors = [];
        let reloads = 0;
        const location = {reload() { reloads++; }};
        const alert = message => errors.push(message);
        const fetch = async (url, options) => {
            calls.push([url, options.method]);
            return {ok: calls.length > 1, json: async () => ({ok: calls.length > 1})};
        };
        const d = dashboard();
        d.init();
        start(); assert.equal(move(120), false);
        media.matches = true;
        media.change();
        assert.equal(typeof handlers.touchmove, 'function');
        assert.equal(move(120), false);
        window.scrollY = 60;
        start(); window.scrollY = 0;
        assert.equal(move(120), false);
        handlers.touchend();
        start(); assert.equal(move(-50), false);
        start(); assert.equal(move(100, 150), false);
        start(); move(30); handlers.touchend();
        start(); move(120); move(20); handlers.touchend();
        start(); move(120); handlers.touchcancel(); handlers.touchend();
        start(); move(120); handlers.touchstart({target, touches: [{}, {}]}); handlers.touchend();
        // Слабый сдвиг вбок и неотменяемые события в начале жеста на iPhone.
        window.scrollY = 0.5;
        start();
        assert.equal(move(0, 2), false);
        assert.equal(move(20, 1, false), false);
        assert.ok(d.pull > 0 && d.pull < 1);
        assert.equal(move(120, 0, false), false);
        assert.equal(d.pull, 1);
        assert.equal(calls.length, 0);
        handlers.touchend();
        assert.equal(d.loading, true);
        start(); move(120); handlers.touchend();
        d.fetchStarLine();
        assert.deepEqual(calls, [['/starline/fetch', 'POST']]);
        await new Promise(setImmediate);
        assert.equal(reloads, 0);
        assert.equal(errors.length, 1);
        assert.equal(d.loading, false);
        start(); assert.equal(move(120), true); handlers.touchend();
        await new Promise(setImmediate);
        assert.equal(reloads, 1);
    """
    subprocess.run(['node', '--input-type=module'], input=gesture + page + harness, text=True, check=True)


@pytest.mark.asyncio
async def test_service_form_preserves_zero(owner):
    if not shutil.which('node'):
        pytest.skip('Node.js is needed for template JavaScript checks')
    html = (await owner.get('/service-plan/page')).text
    script = next(text for text in re.findall(r'<script>(.*?)</script>', html, re.S) if 'function servicePlan()' in text)
    harness = script + "\nconst form = servicePlan(); if (form.optionalNumber(0) !== 0 || form.optionalNumber('0') !== 0 || form.optionalNumber('') !== null) throw Error('Invalid number conversion');"
    result = subprocess.run(['node', '-e', harness], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
async def test_page_resources_are_local_and_available(owner):
    resources = set()
    for path in ('/dashboard', '/setup', '/starline-console', '/service-plan/page', '/login'):
        html = (await owner.get(path)).text
        resources.update(re.findall(r'(?:src|<link [^>]+href)="([^"]+)"', html))
    owner.cookies.clear()
    public = (await owner.get('/')).text
    resources.update(re.findall(r'(?:src|<link [^>]+href)="([^"]+)"', public))
    assert '/static/tiguan.webp' in resources
    assert '<script src=' not in public
    for resource in resources:
        assert resource.startswith('/')
        assert (await owner.get(resource)).status_code == 200


@pytest.mark.asyncio
async def test_styles_and_sprite_use_content_versions(owner):
    """Старый кеш PWA не должен совпадать с новыми стилями и спрайтом."""
    from hashlib import sha256

    await owner.post('/settings/dashboard', json={'layout': 'vehicle'})
    urls = set()
    for page in ('/dashboard', '/service-plan/page', '/reports', '/setup', '/'):
        if page == '/':
            owner.cookies.clear()
        html = (await owner.get(page)).text
        styles = re.findall(r'<link rel="stylesheet" href="([^"]*)"', html)
        sprites = re.findall(r'<use href="([^"#]*)#', html)
        assert styles and sprites
        assert any(url.startswith('/static/carp.css?v=') for url in styles)
        if page != '/':
            assert any(url.startswith('/static/account.css?v=') for url in styles)
        assert all(url.startswith('/static/icons/ui.svg?v=') for url in sprites)
        urls.update(styles + sprites)
        if page == '/dashboard':
            urls.update(re.findall(r'<script src="(/static/pull-refresh\.js[^"]*)"', html))

    for url in urls:
        response = await owner.get(url)
        assert response.status_code == 200
        assert url.endswith('?v=' + sha256(response.content).hexdigest()[:12])


@pytest.mark.asyncio
@pytest.mark.parametrize('path, current', [
    ('/dashboard', '/dashboard'),
    ('/service-plan/page', '/service-plan/page'),
    ('/reports', '/reports'),
    ('/setup', '/setup'),
    ('/starline-console', '/setup'),
])
async def test_mobile_navigation(owner, path, current):
    html = (await owner.get(path)).text
    nav = html.split('<nav class="bottom-nav"', 1)[1].split('</nav>', 1)[0]
    assert re.findall(r'<a href="(/[^"]+)"', nav) == [
        '/dashboard', '/service-plan/page', '/reports', '/setup',
    ]
    assert nav.count('aria-current=') == 1
    assert f'href="{current}" aria-current=' in nav
    if path == '/setup':
        settings = html.split('<main', 1)[1].split('</main>', 1)[0]
        assert 'href="/starline-console"' in settings and 'data-logout' in settings


@pytest.mark.asyncio
async def test_public_pages_keep_guest_menu(client):
    for path in ('/', '/login'):
        html = (await client.get(path)).text
        assert 'id="navigation"' in html and 'bottom-nav' not in html
