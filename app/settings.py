"""Read only an explicit allowlist from local .env; process environment wins."""
import os
from pathlib import Path

KEYS = {'DEEPSEEK_API_KEY', 'DEEPSEEK_MODEL', 'DEEPSEEK_BASE_URL', 'DEEPSEEK_ENABLED'}


def load_local_model_settings(path: Path | None = None):
    path = path or Path(__file__).resolve().parents[1] / '.env'
    if not path.is_file():
        return
    for line in path.read_text('utf-8').splitlines():
        key, separator, value = line.partition('=')
        if separator and key.strip() in KEYS:
            os.environ.setdefault(key.strip(), value.strip())
