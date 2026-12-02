"""Découpage en passages (pipeline 5.1, étape 7 ; cahier des charges 5.2).

Règles :
- un passage ne dépasse jamais `max_tokens` (selon le compteur fourni) ;
- un nouveau titre clôt le passage en cours : pas de passage à cheval sur deux
  sections, pas de chevauchement entre sections ; un titre immédiatement suivi
  d'un sous-titre reste attaché au contenu qui suit ;
- un tableau n'est pas coupé s'il tient dans un passage, sinon il est découpé par
  groupes de lignes en répétant la ligne d'en-tête ;
- le chevauchement reprend des phrases entières de la fin du passage précédent
  (jamais un titre ni un tableau) ;
- chaque passage conserve ses pages de début et de fin et son chemin de sections.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal

from app.ingestion.extractor import Element, ElementKind, rows_to_markdown

CHUNKER_VERSION = "chunker-v1"

TokenCounter = Callable[[str], int]

_TOKEN = re.compile(r"\w+|[^\w\s]")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[«\"(\[A-ZÀ-ÖØ-Þ0-9])")
_ABBREVIATIONS = {"m.", "mm.", "mme.", "mlle.", "dr.", "pr.", "me.", "art.", "cf.", "p.", "no.", "st."}


def approx_token_count(text: str) -> int:
    """Approximation : mots + signes de ponctuation (additive par concaténation).

    Les tokenizers sous-mots des modèles d'embedding produisent davantage de tokens
    (de l'ordre de 1,2 à 1,5 fois en français) : ce compteur est remplacé par le
    tokenizer réel du modèle retenu en phase 3.
    """
    return len(_TOKEN.findall(text))


@dataclass(frozen=True, slots=True)
class ChunkingConfig:
    max_tokens: int = 500
    overlap_tokens: int = 100

    def __post_init__(self) -> None:
        if self.max_tokens < 50:
            raise ValueError("max_tokens doit être au moins égal à 50.")
        if not 0 <= self.overlap_tokens < self.max_tokens // 2:
            raise ValueError("overlap_tokens doit être compris entre 0 et max_tokens / 2.")


@dataclass(frozen=True, slots=True)
class Chunk:
    index: int
    content: str
    page_start: int
    page_end: int
    section_path: tuple[str, ...]
    token_count: int
    has_table: bool

    @property
    def section_title(self) -> str | None:
        return self.section_path[-1] if self.section_path else None


SegmentKind = Literal["heading", "text", "table"]


@dataclass(frozen=True, slots=True)
class _Segment:
    text: str
    page: int
    tokens: int
    kind: SegmentKind
    joiner: str  # séparateur placé avant le segment : nouveau bloc ou suite de phrase


def split_sentences(text: str) -> list[str]:
    """Découpe en phrases, sans couper après « M. », « art. », une initiale, etc."""
    parts = _SENTENCE_END.split(text)
    sentences: list[str] = []
    for part in parts:
        if sentences:
            last_word = sentences[-1].rsplit(" ", 1)[-1].lower()
            is_initial = len(last_word) == 2 and last_word[0].isalpha()
            if last_word in _ABBREVIATIONS or is_initial:
                sentences[-1] = f"{sentences[-1]} {part}"
                continue
        sentences.append(part)
    return [s for s in sentences if s.strip()]


class Chunker:
    def __init__(
        self,
        config: ChunkingConfig | None = None,
        count_tokens: TokenCounter = approx_token_count,
    ) -> None:
        self.config = config or ChunkingConfig()
        self.count = count_tokens
        # Taille maximale d'une phrase ou d'un groupe de lignes : laisse la place au
        # chevauchement en tête du passage suivant.
        self.piece_limit = self.config.max_tokens - self.config.overlap_tokens

    # --- API publique -------------------------------------------------------

    def split(self, elements: Iterable[Element]) -> list[Chunk]:
        self._chunks: list[Chunk] = []
        self._buffer: list[_Segment] = []
        self._sections: list[tuple[int, str]] = []

        for element in elements:
            if element.kind is ElementKind.HEADING:
                self._add_heading(element)
            elif element.kind is ElementKind.TABLE:
                for piece in self._table_pieces(element):
                    self._add(piece, overlap_on_flush=False)
            else:
                for i, piece in enumerate(self._text_pieces(element.text)):
                    joiner = "\n\n" if i == 0 else " "
                    segment = _Segment(piece, element.page_number, self.count(piece), "text", joiner)
                    self._add(segment, overlap_on_flush=True)
        self._flush(with_overlap=False)
        return self._chunks

    # --- Construction des passages -----------------------------------------

    def _add_heading(self, element: Element) -> None:
        if self._has_content():
            self._flush(with_overlap=False)
        level = element.heading_level or 1
        while self._sections and self._sections[-1][0] >= level:
            self._sections.pop()
        self._sections.append((level, element.text))
        self._buffer.append(
            _Segment(element.text, element.page_number, self.count(element.text), "heading", "\n\n")
        )

    def _add(self, segment: _Segment, *, overlap_on_flush: bool) -> None:
        if self._buffer_tokens() + segment.tokens > self.config.max_tokens:
            if self._has_content():
                self._flush(with_overlap=overlap_on_flush and segment.kind == "text")
            else:
                # Seulement des titres en attente : ils restent dans section_path.
                self._buffer.clear()
        self._buffer.append(segment)

    def _flush(self, *, with_overlap: bool) -> None:
        if not self._has_content():
            return  # titres seuls : rattachés au contenu suivant
        content = "".join(
            (seg.joiner if i else "") + seg.text for i, seg in enumerate(self._buffer)
        )
        pages = [seg.page for seg in self._buffer]
        self._chunks.append(
            Chunk(
                index=len(self._chunks),
                content=content,
                page_start=min(pages),
                page_end=max(pages),
                section_path=tuple(title for _, title in self._sections),
                token_count=self.count(content),
                has_table=any(seg.kind == "table" for seg in self._buffer),
            )
        )
        self._buffer = self._overlap_tail() if with_overlap else []

    def _overlap_tail(self) -> list[_Segment]:
        budget = self.config.overlap_tokens
        tail: list[_Segment] = []
        for seg in reversed(self._buffer):
            if seg.kind != "text" or seg.tokens > budget:
                break
            tail.insert(0, seg)
            budget -= seg.tokens
        if not tail and budget and self._buffer and self._buffer[-1].kind == "text":
            # Dernière phrase trop longue : on reprend ses derniers mots.
            last = self._buffer[-1]
            words: list[str] = []
            for word in reversed(last.text.split()):
                if self.count(" ".join([word, *words])) > budget:
                    break
                words.insert(0, word)
            if words:
                text = " ".join(words)
                tail = [_Segment(text, last.page, self.count(text), "text", " ")]
        return tail

    def _has_content(self) -> bool:
        return any(seg.kind != "heading" for seg in self._buffer)

    def _buffer_tokens(self) -> int:
        return sum(seg.tokens for seg in self._buffer)

    # --- Découpage des éléments --------------------------------------------

    def _text_pieces(self, text: str) -> list[str]:
        pieces: list[str] = []
        for sentence in split_sentences(text):
            if self.count(sentence) <= self.piece_limit:
                pieces.append(sentence)
            else:
                pieces.extend(self._word_windows(sentence, self.piece_limit))
        return pieces

    def _word_windows(self, text: str, limit: int) -> list[str]:
        windows: list[str] = []
        current: list[str] = []
        for word in text.split():
            if current and self.count(" ".join([*current, word])) > limit:
                windows.append(" ".join(current))
                current = []
            current.append(word)
        if current:
            windows.append(" ".join(current))
        return windows

    def _table_pieces(self, element: Element) -> list[_Segment]:
        page = element.page_number
        tokens = self.count(element.text)
        if tokens <= self.piece_limit:
            return [_Segment(element.text, page, tokens, "table", "\n\n")]
        if not element.rows:
            return [
                _Segment(w, page, self.count(w), "table", "\n\n")
                for w in self._word_windows(element.text, self.piece_limit)
            ]

        header, *body = element.rows
        pieces: list[_Segment] = []
        group: list[tuple[str, ...]] = []

        def emit() -> None:
            text = rows_to_markdown((header, *group))
            pieces.append(_Segment(text, page, self.count(text), "table", "\n\n"))

        for row in body:
            candidate = rows_to_markdown((header, *group, row))
            if group and self.count(candidate) > self.piece_limit:
                emit()
                group = []
            group.append(row)
        if group:
            emit()
        # Une ligne seule plus longue que la limite est découpée en mots.
        result: list[_Segment] = []
        for piece in pieces:
            if piece.tokens <= self.piece_limit:
                result.append(piece)
            else:
                result.extend(
                    _Segment(w, page, self.count(w), "table", "\n\n")
                    for w in self._word_windows(piece.text, self.piece_limit)
                )
        return result
