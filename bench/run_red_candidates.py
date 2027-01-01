"""Measure RED Retrieve vs Retrieve+Expand pools without a decision model."""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from bench.run_conversation_recall import rank
from bench.run_red_benchmark import FAMILIES, expand, fixture, fingerprint


def measure(root, counts=FAMILIES):
    families = {}
    for family, count in counts.items():
        stats = {"direct": {"complete": 0, "recalled": 0, "ms": 0.0},
                 "compose": {"complete": 0, "recalled": 0, "ms": 0.0}}
        relevant = answerable = 0
        for i in range(count):
            with TemporaryDirectory(dir=root, prefix="world-") as directory:
                case, memory, sessions, session, project = fixture(Path(directory), "test", family, i)
                corpus = memory.recall(sessions, session, project=project, valid_at=case.point)
                before = fingerprint(corpus)
                allowed = {r["id"] for r in corpus}
                if case.denied.intersection(allowed) or not case.relevant <= allowed:
                    raise RuntimeError("incorrect admission")
                relevant += len(case.relevant)
                answerable += int(case.expected is not None)
                started = perf_counter()
                direct = [r["id"] for r in rank(corpus, case.query)]
                retrieved = perf_counter()
                compose = expand(direct, corpus)
                expanded = perf_counter()
                for arm, pool, duration in (("direct", direct, retrieved - started),
                                            ("compose", compose, expanded - started)):
                    if not set(pool) <= allowed or case.denied.intersection(pool):
                        raise RuntimeError("inadmissible evidence")
                    stats[arm]["complete"] += int(case.expected is not None and case.relevant <= set(pool))
                    stats[arm]["recalled"] += len(case.relevant.intersection(pool))
                    stats[arm]["ms"] += duration * 1000
                if before != fingerprint(memory.recall(sessions, session, project=project, valid_at=case.point)):
                    raise RuntimeError("observations changed")
        families[family] = {"cases": count, "answerable": answerable, "relevant": relevant, "pools": stats}
    totals = {}
    for arm in ("direct", "compose"):
        totals[arm] = {
            "candidate_completeness": sum(v["pools"][arm]["complete"] for v in families.values()) /
                sum(v["answerable"] for v in families.values()),
            "candidate_source_recall": sum(v["pools"][arm]["recalled"] for v in families.values()) /
                sum(v["relevant"] for v in families.values()),
            "retrieve_expand_ms_mean": sum(v["pools"][arm]["ms"] for v in families.values()) /
                sum(v["cases"] for v in families.values()),
        }
    return {"protocol": "akasha-red-candidate-stage.v1", "test_cases": sum(counts.values()),
            "model_invocations": 0, "embedding_enabled": False, "pool_metrics": totals,
            "family_counts": families, "permission_violations": 0, "observation_violations": 0}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="akasha-red-pool-") as directory:
        report = measure(Path(directory))
    data = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(data + "\n", encoding="utf-8")
    print(data)
