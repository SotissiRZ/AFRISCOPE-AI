"""Chiffrement des secrets conservés en base (mots de passe des bases externes).

La clé vit dans un fichier à part, jamais sauvegardé avec la base : une copie de la base ne
suffit pas à lire les mots de passe.
"""

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class SecretUnreadable(Exception):
    """La clé a changé, par exemple après une restauration sur une autre machine."""


def _cipher() -> Fernet:
    path = get_settings().secret_key_file
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as file:
            file.write(Fernet.generate_key())
    except FileExistsError:
        pass
    return Fernet(path.read_bytes())


def encrypt(secret: str) -> str:
    return _cipher().encrypt(secret.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _cipher().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise SecretUnreadable from exc
