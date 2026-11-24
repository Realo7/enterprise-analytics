import sqlite3
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def connect(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / 'development.sqlite3', timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(root: Path):
    sql = (Path(__file__).parent / 'migrations/001_initial.sql').read_text('utf-8')
    with connect(root) as db:
        db.executescript(sql)
