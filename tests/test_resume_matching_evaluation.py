"""Synthetic relevance evaluation for the Task 05D matching baseline."""

import json
from math import isclose
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from backend.services.resume_intelligence import (
    build_resume_job_match,
    lexical_text_similarity,
    match_sort_key,
)


DATASET_PATH = Path(__file__).parent / "fixtures" / "resume_matching_labeled.json"


def _dcg(labels):
    return sum((2**label - 1) / __import__("math").log2(rank + 2)
               for rank, label in enumerate(labels))


def evaluate_ranker(dataset=None):
    """Return macro ranking and top-k classification metrics for two baselines."""
    dataset = dataset or json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    cutoff = dataset["cutoff"]
    aggregate = {
        name: {"precision": [], "recall": [], "mrr": [], "ndcg": [], "fp": 0, "fn": 0}
        for name in ("evidence_aware", "tfidf_only")
    }

    for job in dataset["jobs"]:
        ranked = {"evidence_aware": [], "tfidf_only": []}
        for candidate in job["candidates"]:
            result = build_resume_job_match(
                candidate["resume"], job["description"],
                job_skills=job["required_skills"],
            )
            ranked["evidence_aware"].append(
                (candidate, match_sort_key(result), result["lexical_similarity"])
            )
            ranked["tfidf_only"].append(
                (candidate, -lexical_text_similarity(candidate["resume"], job["description"]), 0)
            )

        for name, rows in ranked.items():
            rows.sort(key=lambda row: (row[1], row[0]["id"]))
            labels = [row[0]["label"] for row in rows]
            top = labels[:cutoff]
            relevant = sum(label > 0 for label in labels)
            hits = sum(label > 0 for label in top)
            metrics = aggregate[name]
            metrics["precision"].append(hits / cutoff)
            metrics["recall"].append(hits / relevant if relevant else 0.0)
            metrics["mrr"].append(
                next((1 / (rank + 1) for rank, label in enumerate(labels) if label > 0), 0.0)
            )
            ideal = sorted(labels, reverse=True)[:cutoff]
            metrics["ndcg"].append(_dcg(top) / _dcg(ideal) if _dcg(ideal) else 0.0)
            metrics["fp"] += sum(label == 0 for label in top)
            metrics["fn"] += sum(label > 0 for label in labels[cutoff:])

    return {
        name: {
            "precision_at_k": round(sum(values["precision"]) / len(values["precision"]), 3),
            "recall_at_k": round(sum(values["recall"]) / len(values["recall"]), 3),
            "mrr": round(sum(values["mrr"]) / len(values["mrr"]), 3),
            "ndcg_at_k": round(sum(values["ndcg"]) / len(values["ndcg"]), 3),
            "false_positives_at_k": values["fp"],
            "false_negatives_outside_k": values["fn"],
        }
        for name, values in aggregate.items()
    }


def test_labeled_dataset_has_multiple_domains_and_explicit_relevance_rationales():
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    assert len(dataset["jobs"]) >= 4
    assert all(len(job["candidates"]) >= 5 for job in dataset["jobs"])
    assert {candidate["label"] for job in dataset["jobs"] for candidate in job["candidates"]} == {0, 1, 2}
    assert all(candidate.get("rationale") for job in dataset["jobs"] for candidate in job["candidates"])


def test_evidence_aware_ranker_orders_strong_manual_matches_well():
    metrics = evaluate_ranker()
    # These checks make the synthetic fixture reproducible; they are not claims
    # about production hiring quality or real-world generalization.
    assert metrics["evidence_aware"]["precision_at_k"] >= 0.75
    assert metrics["evidence_aware"]["ndcg_at_k"] >= 0.9


def test_optimized_tfidf_score_matches_sklearn_two_document_reference():
    pairs = [
        ("Python Python engineer with PostgreSQL", "Python API engineer PostgreSQL"),
        ("the and is a", "the and a"),
        ("C++ and C# developer", "C++ developer with C# experience"),
        ("Résumé data engineer — SQL, pandas", "Data engineer SQL and pandas"),
        ("JavaScript React CSS", "Java SQL APIs"),
        ("Python 3.11 / NumPy", "Python NumPy and arrays"),
    ]
    for resume_text, job_text in pairs:
        try:
            vectors = TfidfVectorizer(stop_words="english").fit_transform(
                [resume_text, job_text]
            )
            expected = round(float(cosine_similarity(vectors[0], vectors[1])[0][0]) * 100)
        except ValueError:
            expected = 0
        actual = lexical_text_similarity(resume_text, job_text)
        assert isclose(actual, expected, abs_tol=0)
