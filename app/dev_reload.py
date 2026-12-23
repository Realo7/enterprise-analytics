"""Local development reload status and restart-safe, hashed login sessions."""
import hashlib
import time
from pathlib import Path

from app.database import connect


PROJECT = Path(__file__).resolve().parents[1]


def revisions(project=PROJECT):
    backend, frontend = hashlib.sha256(), hashlib.sha256()
    for folder in ('app', 'scripts'):
        for path in sorted((project / folder).rglob('*')):
            if not path.is_file():
                continue
            target = backend if path.suffix == '.py' else frontend if path.suffix in {'.js', '.css', '.html'} else None
            if target is not None:
                target.update(path.relative_to(project).as_posix().encode())
                target.update(path.read_bytes())
    return {'backend': backend.hexdigest()[:16], 'frontend': frontend.hexdigest()[:16]}


def install_reload_status(api):
    loaded_backend = revisions()['backend']

    @api.get('/api/v1/dev/reload')
    def reload_status():
        current = revisions()
        return {**current, 'ready': current['backend'] == loaded_backend}


class DevelopmentSessions:
    """Session tokens stay out of the database; expiry and logout survive reload."""
    def __init__(self, root):
        self.root = root
        with connect(root) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS development_sessions(
                token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires REAL NOT NULL)''')
            db.execute('DELETE FROM development_sessions WHERE expires<=?', (time.time(),))

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def __setitem__(self, token, session):
        with connect(self.root) as db:
            db.execute('INSERT OR REPLACE INTO development_sessions VALUES(?,?,?)',
                       (self.digest(token), session['user_id'], session['expires']))

    def get(self, token, default=None):
        with connect(self.root) as db:
            row = db.execute('SELECT user_id,expires FROM development_sessions WHERE token_hash=?',
                             (self.digest(token),)).fetchone()
        return dict(row) if row else default

    def pop(self, token, default=None):
        with connect(self.root) as db:
            db.execute('DELETE FROM development_sessions WHERE token_hash=?', (self.digest(token),))
        return default
