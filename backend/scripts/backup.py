"""Sauvegarde et restauration : base de données, documents importés et rapports validés.

Usage (depuis backend/, conteneur afriscope-db démarré) :
    .venv\\Scripts\\python -m scripts.backup E:/sauvegardes
    .venv\\Scripts\\python -m scripts.backup E:/sauvegardes --restaurer E:/sauvegardes/afriscope_20261203_1530.zip

L'archive contient les documents confidentiels en clair : la garder sur un disque chiffré ou
sous clé. Avant une restauration, l'état actuel est lui aussi sauvegardé.
"""

import argparse
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from app.core.config import get_settings

CONTAINER = "afriscope-db"
DUMP = "base.dump"


def _postgres(*command: str, stdin=None, stdout=None) -> None:
    result = subprocess.run(["docker", "exec", "-i", CONTAINER, *command], stdin=stdin, stdout=stdout, stderr=subprocess.PIPE)
    if result.returncode:
        raise SystemExit(f"Échec de {command[0]} : {result.stderr.decode(errors='replace').strip()}")


def _folders() -> dict[str, Path]:
    settings = get_settings()
    return {"documents": settings.storage_dir, "rapports": settings.reports_dir}


def create(target: Path) -> Path:
    settings = get_settings()
    target.mkdir(parents=True, exist_ok=True)
    archive = target / f"afriscope_{datetime.now():%Y%m%d_%H%M%S}.zip"
    partial = archive.with_suffix(".tmp")
    with tempfile.TemporaryDirectory(dir=target) as folder:
        dump = Path(folder) / DUMP
        with dump.open("wb") as output:
            _postgres("pg_dump", "-Fc", "-U", settings.postgres_user, settings.postgres_db, stdout=output)
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as content:
            content.write(dump, DUMP)
            for name, root in _folders().items():
                for path in root.rglob("*"):
                    if path.is_file():
                        content.write(path, f"{name}/{path.relative_to(root).as_posix()}")
    partial.replace(archive)  # une sauvegarde interrompue ne passe pas pour complète
    return archive


def restore(archive: Path, *, database: str | None = None, folders: dict[str, Path] | None = None) -> None:
    settings = get_settings()
    with zipfile.ZipFile(archive) as content, tempfile.TemporaryDirectory() as temporary:
        if content.testzip() is not None:
            raise SystemExit("Archive endommagée : rien n'a été modifié.")
        with Path(content.extract(DUMP, temporary)).open("rb") as dump:
            _postgres(
                "pg_restore", "--clean", "--if-exists", "--single-transaction", "--no-owner",
                "-U", settings.postgres_user, "-d", database or settings.postgres_db, stdin=dump,
            )  # fmt: skip
        for name, root in (folders or _folders()).items():
            for item in content.namelist():
                if item.startswith(f"{name}/"):
                    path = (root / item.removeprefix(f"{name}/")).resolve()
                    if not path.is_relative_to(root.resolve()):
                        raise SystemExit("Archive refusée : chemin hors du dossier prévu.")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content.read(item))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dossier", type=Path, help="où écrire la sauvegarde")
    parser.add_argument("--restaurer", type=Path, metavar="ARCHIVE")
    args = parser.parse_args()
    if args.restaurer and not args.restaurer.is_file():
        sys.exit("Archive introuvable.")
    if args.restaurer and input("Arrêtez d'abord le serveur. Remplacer les données actuelles ? (oui/non) ") != "oui":
        sys.exit("Abandon : rien n'a été modifié.")
    print(f"Sauvegarde : {create(args.dossier)}")
    if args.restaurer:
        restore(args.restaurer)
        print("Restauration terminée : relancez le serveur.")


if __name__ == "__main__":
    main()
