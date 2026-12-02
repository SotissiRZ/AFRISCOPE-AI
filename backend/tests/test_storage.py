import uuid
from pathlib import Path

import pytest

from app.services.storage import LocalFileStorage


def test_save_read_delete_roundtrip(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path)
    org, doc = uuid.uuid4(), uuid.uuid4()

    relative = storage.save(org, doc, "pdf", b"%PDF-contenu")

    assert relative == f"{org}/{doc}.pdf"
    assert storage.read(relative) == b"%PDF-contenu"
    storage.delete(relative)
    assert not storage.exists(relative)


def test_rejects_path_traversal(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "store")
    with pytest.raises(ValueError):
        storage.read("../secret.txt")


@pytest.mark.parametrize("extension", ["../pdf", "p/df", "", "pdf.exe.verylongext"])
def test_rejects_suspicious_extensions(tmp_path: Path, extension: str) -> None:
    with pytest.raises(ValueError):
        LocalFileStorage(tmp_path).save(uuid.uuid4(), uuid.uuid4(), extension, b"x")
