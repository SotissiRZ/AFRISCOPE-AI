import pytest

from app.evaluation.rag_metrics import (
    calibrate_threshold,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from app.evaluation.test_dataset import QUESTIONS, QuestionKind


def test_recall_precision_and_rr() -> None:
    ranked = ["a", "b", "c", "d"]
    relevant = {"b", "z"}
    assert recall_at_k(ranked, relevant, 2) == 0.5
    assert precision_at_k(ranked, relevant, 2) == 0.5
    assert reciprocal_rank(ranked, relevant) == 0.5
    assert reciprocal_rank(ranked, {"z"}) == 0.0
    assert recall_at_k(ranked, set(), 3) == 0.0


def test_separable_groups_give_midpoint_threshold() -> None:
    choice = calibrate_threshold([0.86, 0.88, 0.90], [0.78, 0.80])
    assert choice.separable
    assert choice.threshold == pytest.approx(0.83)


def test_overlapping_groups_maximize_balanced_accuracy() -> None:
    choice = calibrate_threshold([0.80, 0.85, 0.90, 0.95], [0.70, 0.82, 0.75])
    assert not choice.separable
    assert choice.threshold == pytest.approx(0.85)
    assert (choice.answerable_kept, choice.unanswerable_rejected) == (0.75, 1.0)


def test_calibration_requires_both_groups() -> None:
    with pytest.raises(ValueError):
        calibrate_threshold([0.9], [])


def test_dataset_covers_both_organizations_and_all_kinds() -> None:
    assert {q.organization for q in QUESTIONS} == {"kora", "baobab"}
    for org in ("kora", "baobab"):
        kinds = {q.kind for q in QUESTIONS if q.organization == org}
        assert kinds == set(QuestionKind)
    assert all(q.relevant for q in QUESTIONS if q.answerable)
    assert not any(q.relevant for q in QUESTIONS if not q.answerable)
