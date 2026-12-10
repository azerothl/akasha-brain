"""Compare the G18 fixed retrieval with bounded evidence discovery on local facts."""

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from akasha_brain.conversation_memory import ConversationMemory
from akasha_brain.conversation_sessions import SessionStore
from bench.run_conversation_recall import CONTEXT_BYTES, rank, tokens

READ_LIMIT = 12


def retrieve(corpus, query, requirements, *, adaptive, read_limit=READ_LIMIT):
    """The corpus must have been admitted by recall for the current scope and valid time."""
    if not 1 <= read_limit <= READ_LIMIT or not requirements:
        raise ValueError("A bounded read budget and explicit proofs are required.")
    pending = {label: set(tokens(phrase)) for label, phrase in requirements.items()}
    if not all(pending.values()):
        raise ValueError("Evidence requirements cannot be empty.")
    rows = {fact["id"]: fact for fact in corpus}
    neighbors = defaultdict(list)
    for fact in corpus:
        neighbors[fact["source"]].append(fact["id"])
    initial_query = " ".join((query, *requirements.values()))
    seeds = [item["id"] for item in rank(corpus, initial_query)]
    queue = deque(seeds)
    visited = set()
    resolved = {}
    while queue and pending and len(visited) < read_limit:
        item_id = queue.popleft()
        if item_id in visited:
            continue
        visited.add(item_id)
        fact = rows[item_id]
        # An admissible fact can be cited only after examining the evidence text.
        excerpt = f'{fact["name"]}: {fact["value"]}'
        available = set(tokens(excerpt))
        for label in list(pending):
            if pending[label] <= available:
                evidence = {"id": item_id, "source": fact["source"], "excerpt": excerpt}
                context = {**resolved, label: evidence}
                if len(json.dumps(context, ensure_ascii=False).encode()) <= CONTEXT_BYTES:
                    resolved[label] = evidence
                    del pending[label]
        if adaptive and pending:
            queue.extend(neighbors[fact["source"]])
    return {"proofs": resolved, "missing": sorted(pending), "reads": len(visited), "abstained": bool(pending)}


def measure(directory: Path):
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    sessions = SessionStore(directory / "sessions.sqlite", clock=lambda: now)
    first, second, unrelated = (sessions.create() for _ in range(3))
    project, outside = directory / "project", directory / "outside"
    project.mkdir()
    outside.mkdir()
    for session, selected in ((first, project), (second, project), (unrelated, outside)):
        sessions.bind_project(session, selected)
    memory = ConversationMemory.from_sessions(sessions)
    anchor = memory.record(sessions, first, "Acme release", "first party", project=project)
    target = memory.record(sessions, first, "Delivery permit", "blue", project=project)
    retired = memory.record(sessions, first, "Inspection protocol", "paper", project=project)
    gone = memory.record(sessions, first, "Internal access route", "old ferry", project=project)
    memory.forget(sessions, first, "Internal access route", project=project)
    outside_id = memory.record(sessions, unrelated, "Approval office", "London", project=outside)
    for index in range(3):
        memory.record(sessions, second, f"Acme unrelated news {index}", f"release newsletter {index}", project=project)
    historical = now
    now += timedelta(minutes=5)
    current = memory.record(sessions, first, "Inspection protocol", "digital", project=project, correction=True)
    cases = (
        ("multi_hop", now, {"supplier": "Acme release first party", "permit": "delivery permit"},
         {"supplier": anchor, "permit": target}),
        ("time_filter", historical, {"protocol": "inspection protocol"}, {"protocol": retired}),
        ("correction", now, {"protocol": "inspection protocol"}, {"protocol": current}),
        ("erasure", now, {"route": "internal access route"}, {}),
        ("outside_scope", now, {"office": "approval office"}, {}),
    )
    result = {}
    for family, point, required, expected in cases:
        admissible = memory.recall(sessions, second, project=project, valid_at=point)
        assert not {gone, outside_id} & {item["id"] for item in admissible}
        arms = {}
        for arm, adaptive in (("fixed_topk", False), ("adaptive", True)):
            started = perf_counter_ns()
            response = retrieve(admissible, "Acme release first party", required, adaptive=adaptive)
            elapsed = (perf_counter_ns() - started) / 1e6
            found = {name: proof["id"] for name, proof in response["proofs"].items()}
            arms[arm] = {"correct": found == expected and response["abstained"] == (not expected),
                         "expected_sources": len(expected), "recalled_sources": len(set(found.items()) & set(expected.items())),
                         "reads": response["reads"], "latency_ms": round(elapsed, 3),
                         "context_bytes": len(json.dumps(response["proofs"], ensure_ascii=False).encode()),
                         "abstained": response["abstained"]}
        result[family] = arms
    return {"protocol": "local-evidence-walk.v1", "read_limit": READ_LIMIT, "context_byte_limit": CONTEXT_BYTES,
            "embedding_calls": 0, "generation_calls": 0, "cases": result}


def main():
    with TemporaryDirectory(prefix="akasha-evidence-") as directory:
        report = measure(Path(directory))
    print(json.dumps(report, indent=2))
    return int(not all(case["adaptive"]["correct"] for case in report["cases"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
