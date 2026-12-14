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
    if type(read_limit) is not int or not 1 <= read_limit <= READ_LIMIT or not requirements:
        raise ValueError("A bounded read budget and explicit proofs are required.")
    pending = {label: tokens(phrase) for label, phrase in requirements.items()}
    if not all(pending.values()):
        raise ValueError("Evidence requirements cannot be empty.")
    rows = {fact["id"]: fact for fact in corpus}
    if len(rows) != len(corpus) or len({fact.get("scope") for fact in corpus}) > 1:
        raise ValueError("Expected distinct fact identifiers within a single scope.")
    # G18 supplies a scope. In isolated unscoped fixtures each source is independent.
    keys = {(fact.get("scope", fact["source"]), fact["name"].casefold()) for fact in corpus}
    if len(keys) != len(rows):
        raise ValueError("Resolve contradictory revisions through G18 before traversal.")
    neighbors = defaultdict(list)
    for fact in corpus:
        neighbors[fact["source"]].append(fact["id"])
    initial_query = " ".join((query, *requirements.values()))
    seeds = [item["id"] for item in rank(corpus, initial_query)]
    queue = deque(seeds)
    visited = set()
    expanded = set()
    resolved = {}
    while queue and pending and len(visited) < read_limit:
        item_id = queue.popleft()
        if item_id in visited:
            continue
        visited.add(item_id)
        fact = rows[item_id]
        # An admissible fact can be cited only after examining the evidence text.
        excerpt = f'{fact["name"]}: {fact["value"]}'
        # Structured requirements identify a fact by its name or by its exact
        # name and value. Unrelated words scattered across a notice are not proof.
        name = tokens(fact["name"])
        available = name + tokens(fact["value"])
        for label in list(pending):
            if pending[label] == name or pending[label] == available:
                evidence = {"id": item_id, "source": fact["source"], "excerpt": excerpt}
                context = {**resolved, label: evidence}
                if len(json.dumps(context, ensure_ascii=False).encode()) <= CONTEXT_BYTES:
                    resolved[label] = evidence
                    del pending[label]
        if adaptive and pending and fact["source"] not in expanded:
            expanded.add(fact["source"])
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
        result[family] = compare(admissible, "Acme release first party", required, expected)
    # Independent synthetic projects exercise FTS ranking, not a mocked seed order.
    for family, subject, target_name, tag, answer in (
        ("expedition", "Mars field expedition", "launch clearance", "Aurora", "blue"),
        ("travel", "Expo summer itinerary", "ticket category", "Montana", "silver"),
        ("inventory", "Falcon product catalogue", "stock district", "Timber", "Cedar"),
    ):
        folder = directory / family
        folder.mkdir()
        source, noise = sessions.create(), sessions.create()
        for session in (source, noise):
            sessions.bind_project(session, folder)
        context = memory.record(sessions, source, subject, tag, project=folder)
        requested = memory.record(sessions, source, target_name, answer, project=folder)
        first_word, last_word = target_name.split()
        for index in range(3):
            memory.record(sessions, noise, f"{subject} {first_word} notice {index}",
                          f"{subject} {last_word}", project=folder)
        admissible = memory.recall(sessions, noise, project=folder)
        result[family] = compare(admissible, subject, {"context": f"{subject} {tag}", "request": target_name},
                                 {"context": context, "request": requested})
    return {"protocol": "local-evidence-walk.v2", "read_limit": READ_LIMIT, "context_byte_limit": CONTEXT_BYTES,
            "embedding_calls": 0, "generation_calls": 0, "cases": result}


def compare(admissible, query, required, expected):
    arms = {}
    for arm, adaptive in (("fixed_topk", False), ("adaptive", True)):
        started = perf_counter_ns()
        response = retrieve(admissible, query, required, adaptive=adaptive)
        elapsed = (perf_counter_ns() - started) / 1e6
        found = {name: proof["id"] for name, proof in response["proofs"].items()}
        arms[arm] = {"correct": found == expected and response["abstained"] == (not expected),
                     "expected_sources": len(expected), "recalled_sources": len(set(found.items()) & set(expected.items())),
                     "reads": response["reads"], "latency_ms": round(elapsed, 3),
                     "context_bytes": len(json.dumps(response["proofs"], ensure_ascii=False).encode()),
                     "abstained": response["abstained"]}
    return arms


def main():
    with TemporaryDirectory(prefix="akasha-evidence-") as directory:
        report = measure(Path(directory))
    print(json.dumps(report, indent=2))
    return int(not all(case["adaptive"]["correct"] for case in report["cases"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
