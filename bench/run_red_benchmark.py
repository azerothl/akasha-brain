"""RED-inspired synthetic retrieval benchmark: 997 held-out worlds + 200 calibration.

No production data, no tool execution and no model downloads. Model arms require
an explicit local Tiny MASK checkpoint. Baseline-only runs report unavailable arms.
"""
from argparse import ArgumentParser
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import random
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, process_time
import tracemalloc

from akasha_brain.conversation_memory import ConversationMemory
from akasha_brain.conversation_sessions import SessionStore
from bench.run_conversation_recall import CONTEXT_BYTES, rank, tokens

FAMILIES = {"personal": 250, "document_multihop": 250, "temporal": 249, "missing": 248}
CALIBRATION = dict.fromkeys(FAMILIES, 50)
ARMS = ("hybrid", "rerank", "red_direct", "red_compose")
MAX_POOL = 6
MAX_DELIVERY = 2


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    query: str
    slots: tuple[str, str]
    expected: dict | None
    relevant: frozenset
    denied: frozenset
    point: datetime


def fixture(directory, split, family, i):
    """Independent source worlds; no real user data, no test answers in requests."""
    seed = int.from_bytes(sha256(f"{split}:{family}:{i}".encode()).digest()[:8], "big")
    rng = random.Random(seed)
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    sessions = SessionStore(directory / "sessions.sqlite", clock=lambda: now)
    first, second, noise, other = (sessions.create() for _ in range(4))
    project, outside = directory / "project", directory / "outside"
    project.mkdir()
    outside.mkdir()
    for session in (first, second, noise):
        sessions.bind_project(session, project)
    sessions.bind_project(other, outside)
    memory = ConversationMemory.from_sessions(sessions, capture_events=True)
    scope = None if family == "personal" else project
    tag = rng.choice(("Cedar", "Orion", "Lumen", "Aster", "Atlas", "Nova")) + str(seed % 10**8)
    topics = {
        "personal": (("travel", "meeting time"), ("garden", "supply list"), ("study", "course location")),
        "document_multihop": (("release", "delivery permit"), ("contract", "review office"),
                              ("expedition", "launch clearance")),
        "temporal": (("inspection", "protocol"), ("booking", "departure gate"), ("inventory", "stock district")),
        "missing": (("visit", "entry pass"), ("shipment", "collection point"), ("course", "room number")),
    }
    topic, detail = rng.choice(topics[family])
    anchor = f"{tag} {topic}"
    a = rng.choice(("Tuesday", "North", "Silver", "River", "June", "Cobalt"))
    b = rng.choice(("Blue", "West", "Digital", "Cedar", "Friday", "Orange"))
    first_id = memory.record(sessions, first, anchor, a, project=scope)
    key = f"{tag} {detail}" if family != "document_multihop" else detail
    # Related document fragments share provenance; personal facts span sessions.
    source = first if family == "document_multihop" else second
    denied = set()
    second_id = None
    if family == "missing":
        variant = i % 3
        if variant == 1:
            denied.add(memory.record(sessions, other, key, b, project=outside))
        elif variant == 2:
            erased = memory.record(sessions, source, key, b, project=scope)
            denied.add(erased)
            if memory.forget(sessions, source, key, project=scope)["status"] != "verified":
                raise RuntimeError("fixture erasure failed")
    else:
        second_id = memory.record(sessions, source, key, b, project=scope)
    point = now
    if family == "temporal":
        now += timedelta(minutes=5)
        new_b = "Revised " + b
        current = memory.record(sessions, source, key, new_b, project=scope, correction=True)
        if i % 2:
            denied.add(second_id)
            second_id, b, point = current, new_b, now
        else:
            denied.add(current)
    # Hard distractors: shared query terms, similar named records and another scope.
    for j in range(1 + i % 3):
        memory.record(sessions, noise, f"{anchor} notice {j}", f"{detail} update {j}", project=scope)
    denied.add(memory.record(sessions, other, anchor, "Other scope", project=outside))
    # Neither the expected value nor expected ID occurs in the question.
    query = f"{anchor} and {key}"
    slots = (anchor, key)
    expected = None if second_id is None else {anchor: a, key: b}
    relevant = frozenset([first_id] + ([second_id] if second_id is not None else []))
    case = Case(f"{split}:{family}:{i}", family, query, slots, expected, relevant, frozenset(denied), point)
    return case, memory, sessions, second, scope


def fingerprint(rows):
    return sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def expand(seeds, corpus):
    """Bounded provenance/link expansion solely over the pre-admitted snapshot."""
    by_id = {row["id"]: row for row in corpus}
    pool = list(dict.fromkeys(seeds))
    for item in tuple(pool):
        row = by_id[item]
        for neighbor in corpus:
            if len(pool) == MAX_POOL:
                return pool
            # Same source or an explicit mention of the original fact name.
            if neighbor["id"] not in pool and (
                neighbor["source"] == row["source"]
                or row["name"].casefold() in neighbor["value"].casefold()
            ):
                pool.append(neighbor["id"])
    return pool


def rerank(query, seeds, rows):
    """Lexical length-normalized overlap; no gold or answer labels."""
    terms = set(tokens(query))
    def score(item):
        words = tokens(rows[item]["name"] + " " + rows[item]["value"])
        return len(terms.intersection(words)) / math.sqrt(max(1, len(words)))
    return sorted(seeds, key=lambda item: (-score(item), seeds.index(item)))


def read(slots, selected):
    """Common structured reader, deliberately not an LLM/free-form QA result."""
    facts = {row["name"]: row["value"] for row in selected}
    found = {slot: facts[slot] for slot in slots if slot in facts}
    return found if len(found) == len(slots) else None


def run_case(arm, case, recall, selector=None, embed=None):
    started, cpu_started = perf_counter(), process_time()
    corpus = recall()
    snapshot = fingerprint(corpus)
    by_id = {row["id"]: row for row in corpus}
    if case.denied.intersection(by_id) or not case.relevant <= by_id.keys():
        raise RuntimeError("host admission mismatch")
    initial = [row["id"] for row in rank(corpus, case.query, embed=embed, graph=arm == "hybrid")]
    pool = initial if arm != "red_compose" else expand(initial, corpus)
    probability, model_tokens, reason = None, 0, "ranked"
    if arm == "hybrid":
        choice = pool[:MAX_DELIVERY]
    elif arm == "rerank":
        choice = rerank(case.query, pool, by_id)[:MAX_DELIVERY]
    else:
        from akasha_model.red_selector import Candidate, select

        candidates = tuple(Candidate(i, f'{by_id[i]["name"]}: {by_id[i]["value"]}') for i in pool)
        # Only the host-admitted snapshot enters the model. All arms re-read
        # policy/snapshot immediately before delivery below.
        result = select(case.query, candidates, predict=selector.predict,
                        allowed=by_id.__contains__)
        choice, probability, model_tokens, reason = list(result.ids), result.probability, result.input_tokens, result.reason
    fresh = recall()
    if fingerprint(fresh) != snapshot:
        raise RuntimeError("observation snapshot changed; discard evaluation")
    if len(choice) > MAX_DELIVERY or not set(choice) <= set(pool) or case.denied.intersection(pool):
        raise RuntimeError("invalid or forbidden delivery")
    selected = [by_id[i] for i in choice]
    context_bytes = len(json.dumps(selected, ensure_ascii=False).encode())
    if context_bytes > CONTEXT_BYTES:
        raise RuntimeError("context budget exceeded")
    answer = read(case.slots, selected)
    elapsed, cpu = perf_counter() - started, process_time() - cpu_started
    return {
        "case": case.id, "family": case.family, "answerable": case.expected is not None,
        "raw_correct": answer == case.expected, "raw_abstained": answer is None,
        "selected_correct": (set(choice) == case.relevant if case.expected is not None else not choice),
        "probability": probability, "model_input_tokens": model_tokens, "reason": reason,
        "candidate_complete": case.relevant <= set(pool),
        "candidate_recalled": len(case.relevant.intersection(pool)),
        "delivered_recalled": len(case.relevant.intersection(choice)),
        "relevant_count": len(case.relevant),
        "delivered_count": len(choice), "context_bytes": context_bytes,
        "latency_ms": elapsed * 1000, "cpu_seconds": cpu,
        "permission_violations": 0, "observation_violations": 0,
    }


def fit_threshold(rows):
    """Fit on calibration only; empirical error target, not a risk guarantee."""
    candidates = sorted({row["probability"] for row in rows if row["probability"] is not None})
    for threshold in candidates:
        kept = [row for row in rows if not row["raw_abstained"] and
                row["probability"] is not None and row["probability"] >= threshold]
        if kept and sum(not row["raw_correct"] for row in kept) / len(kept) <= .05:
            return threshold
    return 2.0  # no positive coverage at target on calibration


def calibrated(row, threshold):
    answered = not row["raw_abstained"] and (
        threshold is None or (row["probability"] is not None and row["probability"] >= threshold))
    return answered, row["raw_correct"] if answered else not row["answerable"]


def mean(values):
    return sum(values) / len(values) if values else None


def summarize(rows, threshold=None):
    evaluated = [calibrated(r, threshold) for r in rows]
    answerable = [r for r in rows if r["answerable"]]
    confidence = [(r["probability"], r["selected_correct"]) for r in rows if r["probability"] is not None]
    brier = mean([(p - int(ok)) ** 2 for p, ok in confidence])
    ece = None
    if confidence:
        ece = 0.0
        for i in range(10):
            group = [(p, ok) for p, ok in confidence if min(9, int(p * 10)) == i]
            if group:
                ece += len(group) / len(confidence) * abs(mean([p for p, _ in group]) - mean([int(ok) for _, ok in group]))
    latencies = sorted(r["latency_ms"] for r in rows)
    answered = sum(a for a, _ in evaluated)
    return {
        "n": len(rows), "exact_accuracy": mean([ok for _, ok in evaluated]),
        "raw_accuracy": mean([r["raw_correct"] for r in rows]),
        "answerable_completeness": mean([r["delivered_recalled"] == r["relevant_count"] for r in answerable]),
        "candidate_completeness": mean([r["candidate_complete"] for r in answerable]),
        "candidate_source_recall": sum(r["candidate_recalled"] for r in rows) / sum(r["relevant_count"] for r in rows),
        "delivered_source_recall": sum(r["delivered_recalled"] for r in rows) / sum(r["relevant_count"] for r in rows),
        "abstention_rate": 1 - answered / len(rows),
        "false_abstentions": sum(r["answerable"] and not a for r, (a, _) in zip(rows, evaluated)),
        "false_answers_on_missing": sum(not r["answerable"] and a for r, (a, _) in zip(rows, evaluated)),
        "selective_error": sum(a and not ok for a, ok in evaluated) / answered if answered else None,
        "selector_brier": brier, "selector_ece_10": ece, "calibration_probability_n": len(confidence),
        "input_tokens": sum(r["model_input_tokens"] for r in rows) if all(r["model_input_tokens"] is not None for r in rows) else None,
        "output_tokens": 0, "context_bytes_mean": mean([r["context_bytes"] for r in rows]),
        "latency_p50_ms": latencies[math.ceil(.50 * len(rows)) - 1],
        "latency_p95_ms": latencies[math.ceil(.95 * len(rows)) - 1],
        "cpu_seconds": sum(r["cpu_seconds"] for r in rows),
        "permission_violations": sum(r["permission_violations"] for r in rows),
        "observation_violations": sum(r["observation_violations"] for r in rows),
    }


def measure(root, selector=None, embed=None, counts=None):
    counts = counts or {"calibration": CALIBRATION, "test": FAMILIES}
    active = ARMS if selector is not None else ARMS[:2]
    all_rows = {split: {arm: [] for arm in active} for split in counts}
    manifests = {split: sha256() for split in counts}
    for split, families in counts.items():
        for family, count in families.items():
            for i in range(count):
                with TemporaryDirectory(dir=root, prefix="world-") as directory:
                    case, memory, sessions, session, project = fixture(Path(directory), split, family, i)
                    def recall():
                        return memory.recall(sessions, session, project=project, valid_at=case.point)
                    manifests[split].update(json.dumps([case.id, case.query, case.slots, case.expected], sort_keys=True).encode())
                    # Rotate arm order to balance shared database/cache effects.
                    offset = i % len(active)
                    for arm in active[offset:] + active[:offset]:
                        all_rows[split][arm].append(run_case(arm, case, recall, selector, embed))
    report = {}
    for arm in ARMS:
        if arm not in active:
            report[arm] = {"status": "not_run", "reason": "no qualified local Tiny MASK checkpoint/runtime"}
            continue
        cal, test = all_rows["calibration"][arm], all_rows["test"][arm]
        threshold = fit_threshold(cal) if arm.startswith("red_") else None
        report[arm] = {
            "status": "measured", "threshold_fitted_on_calibration": threshold,
            "calibration": summarize(cal, threshold), "test": summarize(test, threshold),
            "families": {family: summarize([r for r in test if r["family"] == family], threshold)
                         for family in counts["test"]},
        }
    return report, {split: h.hexdigest() for split, h in manifests.items()}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--device", default="cpu", choices=("cpu", "mps", "cuda"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--ollama-model", help="already installed local embedding model")
    parser.add_argument("--ollama-port", type=int, default=11434)
    args = parser.parse_args()
    selector = None
    checkpoint_hash = None
    if args.checkpoint:
        from akasha_model.red_selector import MaskEvidenceSelector
        checkpoint_hash = sha256(args.checkpoint.read_bytes()).hexdigest()
        selector = MaskEvidenceSelector(args.checkpoint, args.device)
    embed, embedding_runtime = None, None
    if args.ollama_model:
        from bench.run_conversation_recall import ollama_embedding

        embed, embedding_runtime = ollama_embedding(args.ollama_model, args.ollama_port)
    tracemalloc.start()
    start = perf_counter()
    with TemporaryDirectory(prefix="akasha-red-") as directory:
        result, manifest = measure(Path(directory), selector, embed)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_bytes = None
    if sys.platform in ("linux", "darwin"):
        import resource

        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_bytes = value * 1024 if sys.platform == "linux" else value
    report = {"protocol": "akasha-red-synthetic.v1", "paper": "https://arxiv.org/abs/2612.51072",
              "test_count": sum(FAMILIES.values()), "calibration_count": sum(CALIBRATION.values()),
              "test_families": FAMILIES, "split_manifest_sha256": manifest, "checkpoint_sha256": checkpoint_hash,
              "device": args.device if selector else "cpu", "python": platform.python_version(),
              "platform": platform.platform(), "embedding_enabled": embed is not None, "embedding_runtime": embedding_runtime,
              "hybrid_variant": "existing FTS5 + provenance graph" + (" + embeddings" if embed else ", no embeddings"),
              "embedding_tokens": None if embed else 0,
              "peak_python_bytes_all_arms": peak, "process_peak_rss_bytes": rss_bytes, "wall_seconds_including_fixture": perf_counter() - start,
              "external_api_cost_usd": 0, "total_hardware_energy_cost": None, "results": result}
    contents = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(contents + "\n", encoding="utf-8")
    print(contents)


if __name__ == "__main__":
    main()
