import hashlib
import hmac
import secrets


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600_000)
    return f'pbkdf2_sha256$600000${salt}${digest.hex()}'


def verify_password(password: str, stored: str) -> bool:
    algorithm, rounds, salt, expected = stored.split('$')
    if algorithm != 'pbkdf2_sha256':
        return False
    actual = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), int(rounds))
    return hmac.compare_digest(actual.hex(), expected)
