"""Stockage local des fichiers importés.

Le chemin est construit uniquement à partir d'identifiants générés par le serveur
(`<organisation>/<document>.<ext>`) : le nom fourni par l'utilisateur n'y figure
jamais, ce qui exclut toute traversée de répertoire.
"""

import re
import uuid
from pathlib import Path

_EXTENSION = re.compile(r"^[a-z0-9]{1,10}$")


class LocalFileStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def save(self, organization_id: uuid.UUID, document_id: uuid.UUID, extension: str, data: bytes) -> str:
        if not _EXTENSION.match(extension):
            raise ValueError("Extension de stockage invalide.")
        relative = f"{organization_id}/{document_id}.{extension}"
        path = self._resolve(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)  # écriture atomique
        return relative

    def read(self, relative: str) -> bytes:
        return self._resolve(relative).read_bytes()

    def delete(self, relative: str) -> None:
        self._resolve(relative).unlink(missing_ok=True)

    def remove_organization_dir(self, organization_id: uuid.UUID) -> None:
        """Supprime le répertoire d'une organisation s'il est vide."""
        path = self._resolve(str(organization_id))
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()

    def exists(self, relative: str) -> bool:
        return self._resolve(relative).is_file()

    def _resolve(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Chemin de stockage hors du répertoire autorisé.")
        return path
