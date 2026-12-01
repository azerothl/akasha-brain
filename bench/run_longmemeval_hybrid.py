"""Reclasse des extraits de LongMemEval-S avec BGE-M3 et un graphe lexical."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter_ns

from .run_conversation_recall import ollama_embedding
from .run_longmemeval_retrieval import (
    CONTEXT_BYTES, CORPUS_SHA256, REVISION, TOP_K, context, fts_candidates, sessions, summarize, terms,
)

SHORTLIST = 10
PER_FAMILY = 12
ABSENT_PER_FAMILY = 4


def sample(rows):
    by_family = {}
    for row in rows:
        by_family.setdefault(row["question_type"], []).append(row)
    chosen = []
    for family, members in sorted(by_family.items()):
        members.sort(key=lambda member: sha256(member["question_id"].encode()).hexdigest())
        absent = [row for row in members if row["question_id"].endswith("_abs")][:ABSENT_PER_FAMILY]
        available = [row for row in members if not row["question_id"].endswith("_abs")]
        chosen.extend(absent + available[:PER_FAMILY - len(absent)])
    return chosen


def reorder(question, rows, embed):
    if not rows:
        return [], []
    vectors = embed([question, *(row[2] for row in rows)])
    if len(vectors) != len(rows) + 1 or any(len(vector) != len(vectors[0]) for vector in vectors):
        raise ValueError("Le fournisseur d’embeddings a renvoyé un résultat incomplet.")
    relevant = [sum(a * b for a, b in zip(vectors[0], candidate)) for candidate in vectors[1:]]
    scores = [score + 0.2 / (index + 1) for index, score in enumerate(relevant)]
    labels = [set(terms(row[2])) for row in rows]
    graph = scores.copy()
    for first, source in enumerate(labels):
        links = [relevant[second] * len(source & target) / len(source | target)
                 for second, target in enumerate(labels)
                 if first != second and len(source & target) >= 3]
        graph[first] += 0.2 * max([0, *links])
    ranked = sorted(range(len(rows)), key=lambda index: (-scores[index], index))
    connected = sorted(range(len(rows)), key=lambda index: (-graph[index], index))
    return context(rows[index] for index in ranked), context(rows[index] for index in connected)


def measure(data: Path, embed, *, full: bool = False):
    encoded = data.read_bytes()
    digest = sha256(encoded).hexdigest()
    if digest != CORPUS_SHA256:
        raise ValueError("Le fichier ne correspond pas à la révision publiée de LongMemEval-S.")
    rows = json.loads(encoded)
    chosen = rows if full else sample(rows)
    del rows
    del encoded
    arms = {"fts": {}, "fts_bge_m3": {}, "fts_bge_m3_graph": {}}
    for case in chosen:
        family = case["question_type"]
        expected = set() if case["question_id"].endswith("_abs") else set(case["answer_session_ids"])
        documents = sessions(case)
        start = perf_counter_ns()
        shortlist = fts_candidates(case["question"], documents)[:SHORTLIST]
        direct = context(shortlist)
        direct_ms = (perf_counter_ns() - start) / 1e6
        hybrid, graph = reorder(case["question"], shortlist, embed)
        hybrid_ms = (perf_counter_ns() - start) / 1e6
        for arm, result, duration in (("fts", direct, direct_ms), ("fts_bge_m3", hybrid, hybrid_ms),
                                      ("fts_bge_m3_graph", graph, hybrid_ms)):
            found = {item["source"] for item in result}
            arms[arm].setdefault(family, []).append({
                "expected": len(expected), "hits": len(expected & found), "abstained": not found, "ms": duration,
                "bytes": len(json.dumps(result, ensure_ascii=False).encode("utf-8")),
            })
    return {"protocol": "longmemeval-s-hybrid.v1", "revision": REVISION, "corpus_sha256": digest,
            "questions": len(chosen), "shortlist": SHORTLIST, "top_k": TOP_K, "context_limit_bytes": CONTEXT_BYTES,
            "sample": [row["question_id"] for row in chosen], "shared_hybrid_latency": True,
            "results": {arm: {"overall": summarize([row for rows in families.values() for row in rows]),
                              "families": {family: summarize(rows) for family, rows in families.items()}}
                        for arm, families in arms.items()}}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--ollama-port", type=int, default=11434)
    parser.add_argument("--full", action="store_true", help="Rejouer les 500 questions du corpus fixé")
    parser.add_argument("--auto-device", action="store_true", help="Laisser Ollama choisir le périphérique")
    args = parser.parse_args()
    if not 1 <= args.ollama_port <= 65535:
        parser.error("Le port doit être compris entre 1 et 65535.")
    embed, model = ollama_embedding("bge-m3", args.ollama_port, auto_device=args.auto_device)
    result = measure(args.data, embed, full=args.full)
    print(json.dumps({**result, "embedding_runtime": model}, indent=2))


if __name__ == "__main__":
    main()
