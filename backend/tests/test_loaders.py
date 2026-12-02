import hashlib

import pytest

from app.ingestion.errors import FileTooLargeError, InvalidFileError, UnsupportedFileError
from app.ingestion.loaders import sanitize_filename, validate_upload
from scripts.pdf_builder import PdfBuilder, encrypted_pdf

LIMITS = {"max_bytes": 5 * 1_048_576, "max_pages": 50}


@pytest.fixture(scope="module")
def pdf_bytes() -> bytes:
    return PdfBuilder().heading("Note").paragraph("Contenu de test.").build()


def test_accepts_valid_pdf(pdf_bytes: bytes) -> None:
    result = validate_upload("Rapport T1.PDF", pdf_bytes, **LIMITS)
    assert result.file_type == "pdf"
    assert result.page_count == 1
    assert result.size_bytes == len(pdf_bytes)
    assert result.sha256 == hashlib.sha256(pdf_bytes).hexdigest()


def test_rejects_unsupported_extension(pdf_bytes: bytes) -> None:
    with pytest.raises(UnsupportedFileError, match="non pris en charge"):
        validate_upload("macro.exe", pdf_bytes, **LIMITS)


def test_rejects_content_not_matching_extension() -> None:
    with pytest.raises(UnsupportedFileError, match="ne correspond pas"):
        validate_upload("faux.pdf", b"MZ\x90\x00 ceci est un executable", **LIMITS)


def test_rejects_empty_file() -> None:
    with pytest.raises(InvalidFileError, match="vide"):
        validate_upload("vide.pdf", b"", **LIMITS)


def test_rejects_file_over_size_limit(pdf_bytes: bytes) -> None:
    with pytest.raises(FileTooLargeError):
        validate_upload("gros.pdf", pdf_bytes, max_bytes=len(pdf_bytes) - 1, max_pages=50)


def test_rejects_too_many_pages() -> None:
    builder = PdfBuilder()
    for i in range(3):
        builder.heading(f"Page {i}").page_break()
    with pytest.raises(FileTooLargeError, match="pages"):
        validate_upload("long.pdf", builder.build(), max_bytes=LIMITS["max_bytes"], max_pages=2)


def test_rejects_corrupted_pdf() -> None:
    with pytest.raises(InvalidFileError, match="corrompu"):
        validate_upload("casse.pdf", b"%PDF-1.7\n" + b"\x00garbage" * 50, **LIMITS)


def test_rejects_encrypted_pdf() -> None:
    with pytest.raises(InvalidFileError, match="mot de passe"):
        validate_upload("secret.pdf", encrypted_pdf(), **LIMITS)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\x\\rapport.pdf", "rapport.pdf"),
        ("rap\x00port\n.pdf", "rapport.pdf"),
    ],
)
def test_sanitize_filename_strips_paths_and_control_chars(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected
