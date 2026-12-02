import pytest

from app.ingestion.chunking import (
    Chunker,
    ChunkingConfig,
    approx_token_count,
    split_sentences,
)
from app.ingestion.extractor import Element, ElementKind, rows_to_markdown

SMALL = ChunkingConfig(max_tokens=60, overlap_tokens=15)


def heading(text: str, level: int = 1, page: int = 1) -> Element:
    return Element(ElementKind.HEADING, text, page, heading_level=level)


def para(text: str, page: int = 1) -> Element:
    return Element(ElementKind.PARAGRAPH, text, page)


def table(rows: list[list[str]], page: int = 1) -> Element:
    frozen = tuple(tuple(r) for r in rows)
    return Element(ElementKind.TABLE, rows_to_markdown(frozen), page, rows=frozen)


def sentences(n: int, prefix: str = "Phrase") -> str:
    return " ".join(f"{prefix} numéro {i} sur les dépenses du trimestre." for i in range(n))


# --- Utilitaires --------------------------------------------------------------


def test_approx_token_count_counts_words_and_punctuation() -> None:
    assert approx_token_count("Budget : 12 000 FCFA.") == 6


def test_split_sentences_keeps_abbreviations_and_initials() -> None:
    text = "M. Ouédraogo valide le budget. Voir art. 5 du règlement. J. Traoré signe. Fin."
    assert split_sentences(text) == [
        "M. Ouédraogo valide le budget.",
        "Voir art. 5 du règlement.",
        "J. Traoré signe.",
        "Fin.",
    ]


@pytest.mark.parametrize(("max_tokens", "overlap"), [(40, 0), (100, 50), (100, -1)])
def test_config_rejects_invalid_values(max_tokens: int, overlap: int) -> None:
    with pytest.raises(ValueError):
        ChunkingConfig(max_tokens=max_tokens, overlap_tokens=overlap)


# --- Découpage ------------------------------------------------------------------


def test_short_document_gives_single_chunk_with_heading() -> None:
    chunks = Chunker().split([heading("Note de trésorerie"), para("La trésorerie est stable.")])
    assert len(chunks) == 1
    assert chunks[0].content == "Note de trésorerie\n\nLa trésorerie est stable."
    assert chunks[0].section_title == "Note de trésorerie"
    assert (chunks[0].page_start, chunks[0].page_end) == (1, 1)


def test_long_text_respects_max_tokens_and_overlaps() -> None:
    chunks = Chunker(SMALL).split([para(sentences(20))])
    assert len(chunks) > 2
    assert all(c.token_count <= SMALL.max_tokens for c in chunks)
    for previous, current in zip(chunks, chunks[1:]):
        first_sentence = split_sentences(current.content)[0]
        assert previous.content.endswith(first_sentence)  # chevauchement par phrase entière


def test_every_sentence_is_kept() -> None:
    text = sentences(20)
    chunks = Chunker(SMALL).split([para(text)])
    joined = " ".join(c.content for c in chunks)
    assert all(s in joined for s in split_sentences(text))


def test_new_section_starts_new_chunk_without_overlap() -> None:
    chunks = Chunker(SMALL).split(
        [heading("Achats", 2), para("Les achats augmentent."), heading("Ventes", 2), para("Les ventes baissent.")]
    )
    assert [c.content for c in chunks] == [
        "Achats\n\nLes achats augmentent.",
        "Ventes\n\nLes ventes baissent.",
    ]


def test_heading_followed_by_subheading_stays_attached() -> None:
    chunks = Chunker().split(
        [heading("Rapport T1", 1), heading("1. Budget", 2), para("Écart de 5 %."), heading("2. RH", 2), para("Effectif stable.")]
    )
    assert chunks[0].content == "Rapport T1\n\n1. Budget\n\nÉcart de 5 %."
    assert chunks[0].section_path == ("Rapport T1", "1. Budget")
    assert chunks[1].section_path == ("Rapport T1", "2. RH")


def test_chunk_spanning_pages_records_page_range() -> None:
    chunks = Chunker().split([para("Fin de la page un.", page=1), para("Début de la page deux.", page=2)])
    assert (chunks[0].page_start, chunks[0].page_end) == (1, 2)


def test_small_table_is_kept_whole_with_surrounding_text() -> None:
    rows = [["Poste", "Budget"], ["Achats", "12 000"], ["Salaires", "8 000"]]
    chunks = Chunker().split([para("Voici le budget."), table(rows), para("Commentaire.")])
    assert len(chunks) == 1
    assert chunks[0].has_table
    assert rows_to_markdown(tuple(tuple(r) for r in rows)) in chunks[0].content


def test_large_table_is_split_by_rows_repeating_header() -> None:
    rows = [["Mois", "Montant"]] + [[f"Mois {i}", f"{i * 1000} FCFA"] for i in range(30)]
    chunks = Chunker(SMALL).split([table(rows)])
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.has_table
        assert chunk.token_count <= SMALL.max_tokens
        assert chunk.content.startswith("| Mois | Montant |\n|---|---|")
    assert sum(c.content.count("FCFA") for c in chunks) == 30  # aucune ligne perdue ni dupliquée


def test_overlap_never_repeats_a_table() -> None:
    rows = [["Poste", "Montant"], ["Achats", "12 000"]]
    chunks = Chunker(SMALL).split([table(rows), para(sentences(10))])
    assert sum("| Poste |" in c.content for c in chunks) == 1


def test_overlong_sentence_is_split_into_word_windows() -> None:
    chunks = Chunker(SMALL).split([para(" ".join(["mot"] * 200))])
    assert all(c.token_count <= SMALL.max_tokens for c in chunks)
    assert sum(c.content.count("mot") for c in chunks) >= 200


def test_indices_are_sequential_and_split_is_deterministic() -> None:
    elements = [heading("A"), para(sentences(15)), heading("B"), para(sentences(15))]
    first, second = Chunker(SMALL).split(elements), Chunker(SMALL).split(elements)
    assert [c.index for c in first] == list(range(len(first)))
    assert first == second


def test_empty_input_gives_no_chunk() -> None:
    assert Chunker().split([]) == []
    assert Chunker().split([heading("Titre seul")]) == []
