from app.evaluation.agent_metrics import is_computed_answer, is_correct, part_coverage
from app.evaluation.test_dataset import COMPOSITE_QUESTIONS, QUESTIONS

PARTS = [{"tresorerie-1", "tresorerie-2"}, {"achats-1"}]


def test_part_coverage_counts_parts_with_at_least_one_passage() -> None:
    assert part_coverage({"tresorerie-2", "autre"}, PARTS) == 0.5
    assert part_coverage({"tresorerie-1", "achats-1"}, PARTS) == 1.0
    assert part_coverage(set(), PARTS) == 0.0
    assert part_coverage({"x"}, []) == 0.0


def test_answer_must_cite_every_part() -> None:
    assert is_correct(answerable=True, answered=True, cited={"tresorerie-1", "achats-1"}, parts=PARTS)
    assert not is_correct(answerable=True, answered=True, cited={"tresorerie-1"}, parts=PARTS)
    assert not is_correct(answerable=True, answered=False, cited=set(), parts=PARTS)


def test_unanswerable_question_expects_an_abstention() -> None:
    assert is_correct(answerable=False, answered=False, cited=set(), parts=[])
    assert not is_correct(answerable=False, answered=True, cited={"x"}, parts=[])


def test_dataset_groups() -> None:
    simple = next(q for q in QUESTIONS if q.answerable)
    assert simple.groups == (simple.relevant,)
    assert all(not q.groups for q in QUESTIONS if not q.answerable)
    for q in COMPOSITE_QUESTIONS:
        assert len(q.groups) == 2 and q.answerable
        assert set(q.relevant) == {s for part in q.parts for s in part}


def test_computed_answer_needs_the_right_file_and_amount() -> None:
    expected = ("Ventes", "472 500 000")
    text = "Ventes, janvier à mars 2026 : 472\u202f500\u202f000."
    assert is_computed_answer(expected, text, ["Ventes.csv"])
    assert not is_computed_answer(expected, text, ["Rapport.pdf"])
    assert not is_computed_answer(expected, "Ventes : 1 472 500 000.", ["Ventes.csv"])
    assert not is_computed_answer(expected, "Ventes : 467 900 000.", ["Ventes.csv"])
    assert not is_computed_answer(None, text, ["Ventes.csv"])
