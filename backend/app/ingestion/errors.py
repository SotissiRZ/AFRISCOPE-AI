"""Erreurs d'ingestion. Leurs messages sont destinés à l'utilisateur : ils ne
doivent contenir ni chemin interne, ni extrait du document."""


class IngestionError(Exception):
    """Erreur attendue du pipeline d'ingestion."""


class UnsupportedFileError(IngestionError):
    """Format non pris en charge, ou contenu ne correspondant pas à l'extension."""


class FileTooLargeError(IngestionError):
    """Fichier ou nombre de pages au-delà des limites configurées."""


class InvalidFileError(IngestionError):
    """Fichier vide, corrompu, chiffré ou illisible."""


class ExtractionError(IngestionError):
    """Le fichier est valide mais aucun contenu exploitable n'a pu être extrait."""
