"""Measure retrieval of the deciding clause.

Compares:
- baseline: plain BM25 over every chunk, no metadata filters, no fusion
- production: hybrid BM25 + hashed char-ngram vector RRF with metadata filtering/boosts

Metrics: recall@5, top-1 accuracy, MRR of the deciding clause, overall and by source kind.
Usage: python eval/run_retrieval.py
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from rag.retrieve import Retriever  # noqa: E402


def rank_of(gold_source, gold_locator, ranked_chunks):
    gs = gold_source.lower()
    gl = gold_locator.lower()
    for i, c in enumerate(ranked_chunks, 1):
        if gs in c.source.lower() and gl in c.locator.lower():
            return i
    return None


def eval_mode(retriever, questions, mode):
    rows = []
    for q in questions:
        if mode == "baseline":
            scores = retriever.bm25.get_scores(__import__("rag.retrieve", fromlist=["tokenize"]).tokenize(q["question"]))
            order = sorted(range(len(retriever.chunks)), key=lambda i: (-scores[i], i))
            ranked = [retriever.chunks[i] for i in order]
        else:
            hits = retriever.search(q["question"], k=len(retriever.chunks), role="claims_manager", fusion="hybrid")
            ranked = [c for c, _, _ in hits]
        rank = rank_of(q["gold_source"], q["gold_locator"], ranked)
        rows.append({**q, "rank": rank, "hit5": bool(rank and rank <= 5), "top1": bool(rank == 1), "rr": (1.0 / rank if rank else 0.0)})
    return rows


def summarize(rows):
    n = len(rows)
    return {
        "n": n,
        "recall@5": sum(r["hit5"] for r in rows) / n if n else 0.0,
        "top-1": sum(r["top1"] for r in rows) / n if n else 0.0,
        "mrr": sum(r["rr"] for r in rows) / n if n else 0.0,
    }


def main():
    questions = [json.loads(l) for l in open(ROOT / "eval" / "retrieval_questions.jsonl", encoding="utf-8") if l.strip()]
    r = Retriever()
    baseline = eval_mode(r, questions, "baseline")
    production = eval_mode(r, questions, "production")
    summary = {
        "baseline": summarize(baseline),
        "production": summarize(production),
    }
    kinds = sorted({q["source_kind"] for q in questions})
    by_kind = {}
    for k in kinds:
        b = [x for x in baseline if x["source_kind"] == k]
        p = [x for x in production if x["source_kind"] == k]
        by_kind[k] = {"baseline": summarize(b), "production": summarize(p)}
    print(json.dumps(summary, indent=2))
    print(json.dumps(by_kind, indent=2))
    for q, b, p in zip(questions, baseline, production):
        print(f"{q['id']} {q['source_kind']:<11} baseline_rank={b['rank']} production_rank={p['rank']}  {q['question'][:70]}")
    out = {"summary": summary, "by_kind": by_kind,
           "per_question": [{"id": b["id"], "source_kind": b["source_kind"], "baseline_rank": b["rank"], "production_rank": p["rank"]}
                            for b, p in zip(baseline, production)]}
    with open(ROOT / "eval" / "retrieval_results.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)


if __name__ == "__main__":
    main()
