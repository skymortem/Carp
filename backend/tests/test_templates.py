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

    for url in urls:
        response = await owner.get(url)
        assert response.status_code == 200
        assert url.endswith('?v=' + sha256(response.content).hexdigest()[:12])
