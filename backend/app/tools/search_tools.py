"""Outil de recherche documentaire, exposé aux agents."""

from typing import Protocol

from pydantic import Field

from app.core.permissions import Actor, Permission
from app.rag.retrieval import RetrievedPassage
from app.tools.registry import Tool, ToolArguments


class Retriever(Protocol):
    def search(self, actor: Actor, query: str, *, top_k: int = 5) -> list[RetrievedPassage]: ...


class SearchDocumentsArguments(ToolArguments):
    # 2000 : la recherche initiale reprend la question entière (même limite que le chat).
    # Une requête produite par le modèle est déjà bornée par sa longueur de sortie.
    requete: str = Field(
        min_length=3,
        max_length=2000,
        description="Requête autonome et précise, en français (mots-clés, montants, références).",
    )


class SearchDocumentsTool(Tool):
    """Recherche hybride limitée aux documents que l'utilisateur a le droit de lire.

    Le nombre de résultats est fixé par le serveur, pas par le modèle : la taille de
    ce qui revient dans le contexte reste bornée.
    """

    name = "rechercher_documents"
    description = (
        "Recherche dans les documents de l'organisation accessibles à l'utilisateur. "
        "Renvoie des passages avec document, page, section et similarité."
    )
    arguments = SearchDocumentsArguments
    permission = Permission.DOCUMENTS_READ

    def __init__(self, retriever: Retriever, *, top_k: int = 4) -> None:
        self.retriever = retriever
        self.top_k = top_k

    def run(self, actor: Actor, args: SearchDocumentsArguments) -> list[RetrievedPassage]:
        # L'acteur vient du serveur : le filtre d'accès SQL s'applique comme pour le RAG.
        return self.retriever.search(actor, args.requete, top_k=self.top_k)
