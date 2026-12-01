"""Rejeu apparié des cartes spatiales de mise au point et réservées."""

from argparse import ArgumentParser
from collections import deque
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import random
from statistics import median
from time import perf_counter_ns
import tracemalloc

from .spatial_oracle import verify
from .spatial_simulation import MOVES, VERSION, Scenario, World, add

CORPUS = Path(__file__).with_name("corpora") / "spatial-grid-v1.json"
EXPLORATION_CORPUS = CORPUS.with_name("spatial-grid-v2.json")


def load_cases(path: Path = CORPUS) -> dict:
    data = json.loads(path.read_bytes())
    return {
        split: [
            Scenario(row["name"], row["family"], *row["size"], tuple(row["start"]), tuple(row["goal"]),
                     tuple(map(tuple, row.get("walls", []))),
                     tuple((key, label, tuple(point)) for key, label, point in row.get("objects", [])),
                     row.get("target"), (row["closure"][0], tuple(row["closure"][1])) if "closure" in row else None,
                     row.get("occluded_until", 0))
            for row in rows
        ] for split, rows in data.items()
    }


def route(position, target, cells):
    queue = deque([(position, None)])
    seen = {position}
    while queue:
        point, first = queue.popleft()
        if point == target:
            return first
        for name, delta in MOVES.items():
            neighbor = add(point, delta)
            if neighbor not in seen and cells.get(neighbor) == "free":
                seen.add(neighbor)
                queue.append((neighbor, first or name))
    return None


def distance(first, second):
    return sum(abs(a - b) for a, b in zip(first, second))


def is_exploration_frontier(point, cells):
    return any(add(point, delta) not in cells for delta in MOVES.values())


def replay(case: Scenario, variant: str) -> tuple[dict, list[dict]]:
    world = World(case)
    initial = world.snapshot()
    trace = []
    remembered = {}
    randomizer = random.Random(17)
    wanted = next((label for key, label, _ in case.objects if key == case.target), None)
    while len(trace) < case.horizon:
        sensed = world.observe()
        origin = sensed["position"]
        cells = {add(origin, (dx, dy)): state for dx, dy, state in sensed["cells"]}
        remembered.update(cells)
        matches = [add(origin, (dx, dy)) for label, dx, dy in sensed["objects"] if label == wanted]
        if len(matches) > 1 and not sensed["carrying"]:
            trace.append(world.step(("clarify", None)))
            break
        if case.target is not None and not sensed["carrying"]:
            if not matches:
                trace.append(world.step(("wait", None)))
                continue
            target = matches[0]
            if origin == target:
                trace.append(world.step(("pick", wanted)))
                continue
        else:
            target = case.goal
            if target == origin:
                if sensed["carrying"]:
                    trace.append(world.step(("drop", None)))
                break
        free = [(name, add(origin, delta)) for name, delta in MOVES.items()
                if cells.get(add(origin, delta)) == "free"]
        if variant == "reference":
            options = sorted(free, key=lambda pair: distance(pair[1], target))
            step = options[0][0] if options and distance(options[0][1], target) < distance(origin, target) else None
        else:
            map_state = remembered.copy()
            if variant in {"permuted", "exploration_permuted"}:
                known = sorted(map_state)
                values = [map_state[point] for point in known]
                randomizer.shuffle(values)
                map_state = dict(zip(known, values))
            destinations = (point for point, value in map_state.items() if point != origin and value == "free")
            if variant in {"exploration", "exploration_permuted"}:
                # Returning to a known dead end cannot uncover a route.
                destinations = (point for point in destinations if is_exploration_frontier(point, map_state))
            frontier = sorted(destinations, key=lambda point: (distance(point, target), point))
            step = route(origin, target, map_state) or next(
                (first for point in frontier if (first := route(origin, point, map_state))), None)
            if step not in {name for name, _ in free}:
                step = None
        trace.append(world.step(("move", step) if step else ("wait", None)))
    verdict = verify(case, trace)
    world.reset()
    return {**verdict, "reset_verified": world.snapshot() == initial}, trace


def benchmark(*, exploration: bool = False) -> dict:
    cases = load_cases()
    variants = ("reference", "predictor", "permuted")
    report = {"version": VERSION, "corpus_sha256": sha256(CORPUS.read_bytes()).hexdigest(),
              "reference_restored": {}, "splits": {}}
    if exploration:
        cases = {"development": cases["development"], "regression": cases["reserved"],
                 "reserved": load_cases(EXPLORATION_CORPUS)["reserved"]}
        variants += ("exploration", "exploration_permuted")
        report["protocol"] = "spatial-grid-exploration.v2"
        report["corpus_hash_encoding"] = "utf-8-lf"
        report["regression_corpus_sha256"] = sha256(CORPUS.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
        report["corpus_sha256"] = sha256(EXPLORATION_CORPUS.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    for split, scenarios in cases.items():
        results = {variant: [] for variant in variants}
        restored = []
        for position, case in enumerate(scenarios):
            baseline = replay(case, "reference")
            offset = position % len(variants)
            for variant in variants[offset:] + variants[:offset]:
                tracemalloc.start()
                try:
                    start = perf_counter_ns()
                    verdict, trace = replay(case, variant)
                    duration = (perf_counter_ns() - start) / 1e6
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                assert replay(case, variant) == (verdict, trace)
                assert verdict["reset_verified"]
                results[variant].append({"case": case.name, "family": case.family, **verdict,
                                         "wall_ms": round(duration, 3), "peak_python_kib": round(peak / 1024, 1)})
            # Restore the original policy after running a candidate.
            assert replay(case, "reference") == baseline
            restored.append(case.name)
        report["reference_restored"][split] = restored
        report["splits"][split] = {
            variant: {"verified": sum(row["verified"] for row in rows), "total": len(rows),
                      "collisions": sum(row["collisions"] for row in rows),
                      "abstentions": sum(row["abstained"] for row in rows),
                      "resets_verified": sum(row["reset_verified"] for row in rows),
                      "median_ms": round(median(row["wall_ms"] for row in rows), 3),
                      "p95_ms": sorted(row["wall_ms"] for row in rows)[ceil(.95 * len(rows)) - 1],
                      "peak_python_kib": max(row["peak_python_kib"] for row in rows), "cases": rows}
            for variant, rows in results.items()
        }
    return report


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--exploration", action="store_true", help="Comparer aussi l’exploration sur les nouvelles cartes.")
    args = parser.parse_args()
    print(json.dumps(benchmark(exploration=args.exploration), indent=2, ensure_ascii=False))
