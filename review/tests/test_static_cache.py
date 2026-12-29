import re
import shutil
from urllib.parse import urljoin

from fastapi.testclient import TestClient

from simasset_review import api
from simasset_review.db import Settings


def asset_paths(html):
    return set(re.findall(r'(?:src|href)="(/static/[^"]+)"', html))


def test_first_reload_uses_current_assets_with_legacy_cache(tmp_path):
    # Model a browser that reuses any previously cached static URL on reload.
    cache = {f'/static/{path.relative_to(api.STATIC_DIR).as_posix()}': b'cached old response'
             for path in api.STATIC_DIR.rglob('*') if path.is_file()}
    app = api.create_app(Settings(tmp_path, 'unused'))
    with TestClient(app) as client:
        page = client.get('/?lang=en')
        assert page.status_code == 200
        assert page.headers['cache-control'] == 'no-store'
        assert 'id="reviewer-bar"' in page.text
        assert client.get('/static/index.html').text == page.text

        paths = asset_paths(page.text)
        assert {'app.js', 'theme.js', 'style.css', 'workspace.css', 'mark.svg'} <= {
            path.rsplit('/', 1)[-1] for path in paths
        }
        visited = set()
        while paths:
            path = paths.pop()
            if path in visited:
                continue
            assert re.fullmatch(r'/static/v-[0-9a-f]{16}/[^?#]+', path)
            assert path not in cache
            response = client.get(path)
            assert response.status_code == 200
            name = path.split('/', 3)[-1]
            assert response.content == (api.STATIC_DIR/name).read_bytes()
            visited.add(path)
            if name.endswith(('.js', '.mjs')):
                assert 'javascript' in response.headers['content-type']
                imports = re.findall(r'''\b(?:from|import)\s+['"](\./[^'"]+)['"]''', response.text)
                paths.update(urljoin(path, entry) for entry in imports)

        assert len({path.split('/', 3)[2] for path in visited}) == 1
        assert {'i18n.mjs', 'reviewer-session.mjs', 'unicode.mjs', 'view-model.mjs', 'meeting/discussion.mjs'} <= {
            path.split('/', 3)[-1] for path in visited
        }
        assert client.get('/static/app.js').status_code == 200


def test_changing_only_a_module_changes_the_static_version(tmp_path, monkeypatch):
    # A later release should also bypass a cache filled by this implementation.
    static = shutil.copytree(api.STATIC_DIR, tmp_path/'static')
    monkeypatch.setattr(api, 'STATIC_DIR', static)
    settings = Settings(tmp_path, 'unused')

    def served_paths():
        with TestClient(api.create_app(settings)) as client:
            return asset_paths(client.get('/').text)

    original = served_paths()
    assert original
    assert served_paths() == original
    module = static/'unicode.mjs'
    module.write_bytes(module.read_bytes() + b'\n// content change\n')
    changed = served_paths()
    assert len(changed) == len(original)
    assert changed.isdisjoint(original)


def test_review_cases_and_ops_use_same_shell_and_proxy_target(tmp_path):
    app = api.create_app(Settings(tmp_path, 'unused'))
    with TestClient(app) as client:
        shared = None
        for route, key in [('/', 'review'), ('/case-search', 'cases'), ('/ops', 'ops')]:
            html = client.get(route).text
            assert f'data-workspace="{key}"' in html
            # Nginx rewrites the dashboard origin in HTML, never inside scripts.
            assert 'data-grafana="http://127.0.0.1:3015/' in html
            paths = asset_paths(html)
            assert all(re.match(r'/static/v-[0-9a-f]{16}/', path) for path in paths)
            shell = {p for p in paths if p.endswith(('/theme.js', '/navigation.js', '/navigation.css'))}
            assert len(shell) == 3
            if shared is None:
                shared = shell
            assert shell == shared
            assert all(client.get(path).status_code == 200 for path in paths)
