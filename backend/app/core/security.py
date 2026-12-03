"""Mots de passe et jetons de session (bibliothèque standard uniquement)."""

import base64
import hashlib
import hmac
import secrets
import unicodedata

# scrypt, paramètres recommandés par l'OWASP : 32 Mo et environ 0,2 s par vérification.
_N, _R, _P = 2**15, 8, 3
_MAXMEM = 64 * 1024 * 1024

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


def _derive(password: str, salt: bytes, n: int = _N, r: int = _R, p: int = _P) -> bytes:
    # NFKC : « é » saisi sur deux claviers différents donne le même mot de passe.
    normalized = unicodedata.normalize("NFKC", password).encode()
    return hashlib.scrypt(normalized, salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    encoded = (base64.b64encode(part).decode() for part in (salt, _derive(password, salt)))
    return "$".join(["scrypt", str(_N), str(_R), str(_P), *encoded])


def verify_password(password: str, stored: str | None) -> bool:
    """Durée identique pour un compte absent ou sans mot de passe : rien n'est révélé."""
    try:
        _, n, r, p, salt, expected = (stored or "").split("$")
    except ValueError:
        _derive(password, b"0" * 16)
        return False
    derived = _derive(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(derived, base64.b64decode(expected))


def new_token() -> str:
    return secrets.token_urlsafe(32)


def temporary_password() -> str:
    return secrets.token_urlsafe(12)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
