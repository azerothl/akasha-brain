"""Rejeu contrastif du compromis entre rappel et abstention, sans activation produit."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from time import perf_counter_ns

from akasha_brain.general_documents import terms
from bench.run_conversation_recall import ollama_embedding, rank

CORPUS = Path(__file__).with_name("corpora") / "conversation-abstention-v1.json"


def measure(embed=None) -> dict:
    source = CORPUS.read_text(encoding="utf-8")
    dataset = json.loads(source)
    corpus = [
        {**fact, "id": index, "source": f"synthetic-session-{index // 2}", "valid_from": "2026-11-27", "valid_to": None}
        for index, fact in enumerate(dataset["facts"])
    ]
    arms = {"sqlite": (None, False), "sqlite_with_evidence_gate": (None, True)}
    if embed is not None:
        arms.update({"hybrid": (embed, False), "hybrid_with_evidence_gate": (embed, True)})
    results = {}
    for arm, (embedding, evidence_gate) in arms.items():
        rows = []
        for task in dataset["cases"]:
            query, expected = task["query"], task["expected"]
            start = perf_counter_ns()
            selection = rank(corpus, query, embed=embedding)
            if evidence_gate:
                question = terms(query)
                selection = [item for item in selection if len(question & terms(
                    item["name"] + " " + corpus[item["id"]]["value"])) >= min(2, len(question))]
            elapsed = (perf_counter_ns() - start) / 1e6
            recalled = [item["id"] for item in selection]
            rows.append({"family": task["family"], "expected": expected, "recalled": recalled,
                         "correct": expected in recalled if expected is not None else not recalled,
                         "latency_ms": round(elapsed, 3),
                         "context_bytes": len(json.dumps(selection, ensure_ascii=False).encode("utf-8"))})
        results[arm] = {"positive_recalled": sum(row["correct"] for row in rows if row["expected"] is not None),
                        "negative_abstained": sum(row["correct"] for row in rows if row["expected"] is None),
                        "latency_p95_ms": sorted(row["latency_ms"] for row in rows)[ceil(.95 * len(rows)) - 1],
                        "cases": rows}
    return {"protocol": "conversation-abstention.v1", "corpus_sha256_utf8_lf": sha256(source.encode()).hexdigest(),
            "active_policy": "akasha", "results": results}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--ollama-model")
    parser.add_argument("--ollama-port", type=int, default=11434)
    args = parser.parse_args()
    runtime = None
    embed = None
    if args.ollama_model:
        if not 1 <= args.ollama_port <= 65535:
            parser.error("Le port doit être compris entre 1 et 65535.")
        embed, runtime = ollama_embedding(args.ollama_model, args.ollama_port)
    report = measure(embed)
    if runtime:
        report["embedding_runtime"] = runtime
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
