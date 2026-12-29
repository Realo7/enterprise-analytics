"""Identify local code without reading secrets or customer files."""
import hashlib
from pathlib import Path

VERSION = '0.11.0'


def source_identity():
    root = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob('*')):
        if path.is_file() and path.suffix in {'.py', '.html', '.js', '.css', '.sql'}:
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return {'version': VERSION, 'build_id': digest.hexdigest()[:16],
            'workspace_id': hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16],
            'supported_formats': ['.xls', '.xlsx', '.csv']}
