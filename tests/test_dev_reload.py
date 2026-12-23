import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.database import connect
from app.dev_reload import DevelopmentSessions, revisions
from app.main import create_app
from app.security import hash_password
from scripts.run_local import matches


def test_session_survives_reload_and_logout_revokes_it(tmp_path):
    token = 'fictional-development-token'
    store = DevelopmentSessions(tmp_path)
    store[token] = {'user_id': 'owner', 'expires': time.time() + 3600}
    restarted = DevelopmentSessions(tmp_path)
    assert restarted.get(token)['user_id'] == 'owner'
    with connect(tmp_path) as db:
        stored = db.execute('SELECT token_hash FROM development_sessions').fetchone()[0]
        assert stored != token and len(stored) == 64
    assert token.encode() not in (tmp_path / 'development.sqlite3').read_bytes()
    restarted.pop(token)
    assert store.get(token) is None
    store[token] = {'user_id': 'owner', 'expires': time.time() - 1}
    assert DevelopmentSessions(tmp_path).get(token) is None


def test_revisions_ignore_imports_and_distinguish_backend_from_frontend(tmp_path):
    (tmp_path / 'app' / 'static').mkdir(parents=True)
    (tmp_path / '.local').mkdir()
    python = tmp_path / 'app' / 'main.py'
    js = tmp_path / 'app' / 'static' / 'app.js'
    python.write_text('version = 1')
    js.write_text('let version = 1;')
    original = revisions(tmp_path)
    (tmp_path / '.local' / 'data.csv').write_text('customer data')
    assert revisions(tmp_path) == original
    js.write_text('let version = 2;')
    frontend = revisions(tmp_path)
    assert frontend['backend'] == original['backend']
    assert frontend['frontend'] != original['frontend']
    python.write_text('version = 2')
    assert revisions(tmp_path)['backend'] != original['backend']


def test_reload_endpoint_only_enabled_by_development_launcher(tmp_path, monkeypatch):
    monkeypatch.delenv('ANALYTICS_DEV_RELOAD', raising=False)
    disabled = create_app(tmp_path)
    assert not any(getattr(r, 'path', '') == '/api/v1/dev/reload' for r in disabled.routes)
    monkeypatch.setenv('ANALYTICS_DEV_RELOAD', '1')
    loaded = {'backend': 'loaded', 'frontend': 'v1'}
    monkeypatch.setattr('app.dev_reload.revisions', lambda: dict(loaded))
    app = create_app(tmp_path)
    status = next(r.endpoint for r in app.routes if getattr(r, 'path', '') == '/api/v1/dev/reload')
    assert status()['ready']
    loaded['frontend'] = 'v2'
    assert status()['ready'] and status()['frontend'] == 'v2'
    loaded['backend'] = 'modified'
    assert not status()['ready']
    reloaded = create_app(tmp_path)
    assert next(r.endpoint for r in reloaded.routes
                if getattr(r, 'path', '') == '/api/v1/dev/reload')()['ready']


def test_launcher_does_not_reuse_server_without_reload():
    expected = {'version': '1', 'build_id': 'b', 'workspace_id': 'w', 'dev_reload': True}
    old = {'mode': 'local-development', **expected, 'dev_reload': False}
    assert not matches(old, expected)
    assert matches({**old, 'dev_reload': True}, expected)


def test_reloaded_auth_rechecks_user_and_rejects_expired_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv('ANALYTICS_DEV_RELOAD', '1')
    first = create_app(tmp_path)
    with connect(tmp_path) as db:
        db.execute('INSERT INTO tenants VALUES(?,?)', ('a', 'Demo'))
        db.execute('INSERT INTO users VALUES(?,?,?,?,?,1)',
                   ('u', 'a', 'demo', hash_password('fictional-password'), 'owner'))
    login = next(r.endpoint for r in first.routes if getattr(r, 'path', '') == '/api/v1/auth/login')
    token = login(SimpleNamespace(username='demo', password='fictional-password'))['token']
    second = create_app(tmp_path)
    me = next(r for r in second.routes if getattr(r, 'path', '') == '/api/v1/me')
    member = me.dependant.dependencies[0].call
    credentials = HTTPAuthorizationCredentials(scheme='Bearer', credentials=token)
    assert member(credentials)['tenant_id'] == 'a'
    with connect(tmp_path) as db:
        db.execute('UPDATE users SET active=0 WHERE id=?', ('u',))
    with pytest.raises(HTTPException) as caught:
        member(credentials)
    assert caught.value.status_code == 401
    with connect(tmp_path) as db:
        db.execute('UPDATE users SET active=1 WHERE id=?', ('u',))
    DevelopmentSessions(tmp_path)[token] = {'user_id': 'u', 'expires': time.time() - 1}
    with pytest.raises(HTTPException) as caught:
        member(credentials)
    assert caught.value.status_code == 401
