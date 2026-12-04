"""Lecture des pages numérisées (pipeline 5.1, étape 5).

Le moteur Tesseract est inclus dans PyMuPDF : seules les données de langue sont ajoutées
(`tessdata/`, licence Apache 2.0). Chaque page est redressée, puis ses traits de tableau sont
effacés de l'image, car ils faussent la lecture des chiffres, et redessinés dans le résultat.
L'extracteur lit ensuite ces pages comme celles d'un PDF ordinaire, tableaux compris.

La lecture se fait dans un processus à part : Tesseract figerait le serveur environ une seconde
par page.
"""

import subprocess
import sys
from pathlib import Path

import numpy as np
import pymupdf
from pymupdf import mupdf
from scipy import ndimage

from app.ingestion.errors import ExtractionError

TESSDATA = Path(__file__).parent / "tessdata"
DPI = 300
MAX_SIDE = 5000  # pixels : un A3 à 300 points par pouce ; borne la mémoire des pages géantes
PAGE_TIMEOUT_S = 60

_MIN_LINE = {1: 210, 0: 120}  # longueur minimale d'un trait horizontal (1) ou vertical (0), en pixels
_MAX_THICKNESS = 15
_INK = 0.75  # plus sombre que 75 % de la teinte du papier
_GRAIN = 0.85  # plus clair que 85 % : grain du papier, que Tesseract lirait comme des lettres

Line = tuple[float, float, float, float]


def read_scans(data: bytes, pages: list[int]) -> bytes:
    """PDF composé des seules pages demandées (à partir de 0), avec leur texte reconnu."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "app.ingestion.ocr", *map(str, pages)],
            input=data,
            capture_output=True,
            cwd=Path(__file__).parents[2],
            timeout=PAGE_TIMEOUT_S * (len(pages) + 1),
            check=True,
        )
    except subprocess.SubprocessError as exc:
        raise ExtractionError("La lecture de ce document numérisé a échoué.") from exc
    return result.stdout


def _recognize(page: pymupdf.Page) -> pymupdf.Document:
    zoom = min(DPI / 72, MAX_SIDE / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
    angle = mupdf.fz_detect_skew(pix.this)
    if angle:
        pix = pymupdf.Pixmap(mupdf.fz_deskew_pixmap(pix.this, angle, mupdf.FZ_DESKEW_BORDER_MAINTAIN))
    # Le redressement ajoute une couche de transparence, ignorée ici.
    image = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w * pix.n : pix.n].copy()
    lines = erase_lines(image)
    image[image > np.median(image) * _GRAIN] = 255

    # Tesseract ne rend aucun texte sur une image en niveaux de gris.
    clean = pymupdf.Pixmap(pymupdf.csRGB, pix.w, pix.h, np.repeat(image, 3, axis=1).tobytes(), 0)
    clean.set_dpi(round(zoom * 72), round(zoom * 72))
    ocr = clean.pdfocr_tobytes(compress=False, language="fra", tessdata=str(TESSDATA))
    read = pymupdf.open(stream=ocr, filetype="pdf")
    for image_info in read[0].get_images():
        read[0].delete_image(image_info[0])  # seul le texte sert
    scale = read[0].rect.width / pix.w
    for x0, y0, x1, y1 in lines:
        read[0].draw_line((x0 * scale, y0 * scale), (x1 * scale, y1 * scale), width=0.5)
    return read


def erase_lines(image: np.ndarray) -> list[Line]:
    """Efface les traits droits de l'image et rend leurs coordonnées en pixels."""
    paper = int(np.median(image))
    ink = (image < paper * _INK).astype(np.uint8)
    lines: list[Line] = []
    for axis, length in _MIN_LINE.items():
        across = 1 - axis
        # Tolère un trait un peu penché ou interrompu, puis ne garde que les longues suites de points.
        mask = ndimage.maximum_filter1d(ink, 3, axis=across)
        mask = ndimage.minimum_filter1d(ndimage.maximum_filter1d(mask, 5, axis=axis), 5, axis=axis)
        mask = ndimage.maximum_filter1d(ndimage.minimum_filter1d(mask, length, axis=axis), length, axis=axis)
        for rows, columns in ndimage.find_objects(ndimage.label(mask)[0]):
            top, bottom, left, right = rows.start, rows.stop, columns.start, columns.stop
            if min(bottom - top, right - left) > _MAX_THICKNESS:
                continue
            if axis == 1:
                sides = ink[max(0, top - 4) : max(0, top - 1), left:right], ink[bottom + 1 : bottom + 4, left:right]
                line = (left, (top + bottom) / 2, right, (top + bottom) / 2)
            else:
                sides = ink[top:bottom, max(0, left - 4) : max(0, left - 1)], ink[top:bottom, right + 1 : right + 4]
                line = ((left + right) / 2, top, (left + right) / 2, bottom)
            # Le milieu d'un mot forme aussi une suite de points, mais ses lettres débordent.
            if any(side.size and side.mean() > 0.15 for side in sides):
                continue
            lines.append(line)
            image[max(0, top - 1) : bottom + 1, max(0, left - 1) : right + 1] = paper
    return lines


def main() -> None:
    output = sys.stdout.buffer
    pymupdf.set_messages(stream=sys.stderr)  # la sortie standard ne transporte que le PDF
    source = pymupdf.open(stream=sys.stdin.buffer.read(), filetype="pdf")
    result = pymupdf.open()
    for number in map(int, sys.argv[1:]):
        result.insert_pdf(_recognize(source[number]))
    output.write(result.tobytes(garbage=3, deflate=True))


if __name__ == "__main__":
    main()
