"""Réception et validation des fichiers (pipeline 5.1, étapes 1 à 3).

Le fichier est traité comme une donnée non fiable : on vérifie le type réel par
signature (et non par l'extension seule), la taille, puis l'ouverture effective.
"""

import hashlib
import io
import zipfile
from dataclasses import dataclass
from pathlib import PurePath

import pymupdf

from app.ingestion.errors import FileTooLargeError, InvalidFileError, UnsupportedFileError
from app.ingestion.office import decode_text

# Signature attendue dans le premier kilo-octet ; aucune pour les fichiers texte.
SUPPORTED_TYPES: dict[str, bytes] = {
    "pdf": b"%PDF-",
    "docx": b"PK\x03\x04",
    "xlsx": b"PK\x03\x04",
    "csv": b"",
    "txt": b"",
    "md": b"",
}
_OFFICE_PARTS = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml"}
MAX_UNPACKED_BYTES = 300 * 1_048_576  # Word et Excel sont des archives compressées

MAX_FILENAME_LENGTH = 255


@dataclass(frozen=True, slots=True)
class ValidatedFile:
    filename: str
    file_type: str
    data: bytes
    size_bytes: int
    sha256: str


def sanitize_filename(filename: str) -> str:
    """Nom affichable uniquement (jamais utilisé comme chemin de stockage)."""
    name = PurePath(filename.replace("\\", "/")).name
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    if not name:
        raise InvalidFileError("Nom de fichier invalide.")
    return name[-MAX_FILENAME_LENGTH:]


def detect_type(filename: str, data: bytes) -> str:
    extension = PurePath(filename).suffix.lower().lstrip(".")
    signature = SUPPORTED_TYPES.get(extension)
    if signature is None:
        raise UnsupportedFileError(
            f"Format « .{extension or '?'} » non pris en charge "
            f"(formats acceptés : {', '.join(SUPPORTED_TYPES)})."
        )
    # Certains PDF ont quelques octets parasites avant l'en-tête : la norme tolère 1 Ko.
    if signature not in data[:1024]:
        raise UnsupportedFileError(
            f"Le contenu du fichier ne correspond pas à un fichier .{extension}"
            + (", ou il est protégé par mot de passe." if extension in _OFFICE_PARTS else ".")
        )
    return extension


def _check_pdf(data: bytes, max_pages: int) -> None:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise InvalidFileError("PDF corrompu ou illisible.") from exc
    with doc:
        if doc.needs_pass or doc.is_encrypted:
            raise InvalidFileError("PDF protégé par mot de passe : non pris en charge.")
        if doc.page_count == 0:
            raise InvalidFileError("PDF sans aucune page.")
        if doc.page_count > max_pages:
            raise FileTooLargeError(
                f"PDF de {doc.page_count} pages : la limite est de {max_pages} pages."
            )


def _check_office(data: bytes, file_type: str) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            parts = {info.filename: info.file_size for info in archive.infolist()}
    except zipfile.BadZipFile as exc:
        raise InvalidFileError(f"Fichier .{file_type} corrompu ou illisible.") from exc
    if _OFFICE_PARTS[file_type] not in parts:
        raise UnsupportedFileError(f"Le contenu du fichier ne correspond pas à un fichier .{file_type}.")
    if sum(parts.values()) > MAX_UNPACKED_BYTES:
        raise FileTooLargeError("Fichier trop volumineux une fois décompressé.")


def validate_upload(
    filename: str, data: bytes, *, max_bytes: int, max_pages: int
) -> ValidatedFile:
    """Valide un fichier reçu. Lève une IngestionError explicite en cas de refus."""
    clean_name = sanitize_filename(filename)
    if not data:
        raise InvalidFileError("Fichier vide.")
    if len(data) > max_bytes:
        raise FileTooLargeError(
            f"Fichier de {len(data) / 1_048_576:.1f} Mo : "
            f"la limite est de {max_bytes / 1_048_576:.0f} Mo."
        )
    file_type = detect_type(clean_name, data)
    if file_type == "pdf":
        _check_pdf(data, max_pages)
    elif file_type in _OFFICE_PARTS:
        _check_office(data, file_type)
    else:
        decode_text(data)
    return ValidatedFile(
        filename=clean_name,
        file_type=file_type,
        data=data,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )
