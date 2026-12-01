"""Politique d'observation pour la bibliothèque de workflows, sans promotion."""

from argparse import ArgumentParser
import json
from math import isfinite
from pathlib import Path
import sqlite3
from statistics import median

from .memory import NOTES_SCOPE, NotesMemory, read
from .memory_store import MemoryRefusal
from .memory_workflows import GOAL_FILE, HIDDEN, WorkflowLibrary, load_catalog, observe
from .planning import PlanningError
from .retention import load_policy


def utility_score(relevance, successes, attempts, cost):
    reliability = (successes + 1) / (attempts + 2)
    return 0.6 * relevance + 0.3 * reliability + 0.1 / (1 + cost)


class ObservedWorkflowLibrary(WorkflowLibrary):
    def run(self, goal: dict, runtime, *, desktop: bool, trace_id: str | None = None) -> dict:
        result = super().run(goal, runtime, desktop=desktop, trace_id=trace_id)
        if result["status"] != "passed" or trace_id is not None:
            return result
        index = result["selection"]["index"]
        policy = load_policy()
        with self.memory.access() as (control, db):
            try:
                self.memory.save(control, db, kind="workflow_cost", scope=NOTES_SCOPE, now=self.memory.clock(),
                                 policy=policy, parents=(index, result["trace"]),
                                 payload={"index": index, "sandbox_wall_s": result["sandbox_wall_s"]})
            except MemoryRefusal as error:
                if error.code not in HIDDEN:
                    raise
        return result

    def compare(self, goal: dict, catalog: dict, context) -> dict:
        current = super().compare(goal, catalog, context)
        with self.memory.access() as (control, db):
            active = self.active(control)
            candidates = self.candidates(control, db, active, goal, catalog, context) if active["memory_enabled"] else []
            observed = self.observe_utility(control, db, candidates)
        return {**current, "utility_shadow": observed}

    def observe_utility(self, control, db, candidates: list[dict]) -> dict | None:
        policy = load_policy()
        now = self.memory.clock()
        eligible = []
        for entry in candidates:
            if entry["refusals"]:
                continue
            times = []
            rows = db.execute("""SELECT id FROM memory_items WHERE scope = ? AND kind = 'workflow_cost'
                AND json_extract(payload, '$.index') = ?
                ORDER BY created_at DESC LIMIT 16""", (NOTES_SCOPE, entry["index"]))
            for row in rows:
                try:
                    cost = read(self.memory, control, db, row["id"], "workflow_cost", now, policy)
                except MemoryRefusal as error:
                    if error.code not in HIDDEN:
                        raise
                    continue
                elapsed = cost.get("sandbox_wall_s")
                if type(elapsed) in (int, float) and isfinite(elapsed) and 0 <= elapsed:
                    times.append(elapsed)
            if not times:
                continue
            history = self.skill_state(control, entry["workflow"])
            cost = median(times)
            score = utility_score(entry["score"], history["successes"], history["attempts"], cost)
            eligible.append({**entry, "utility": score, "median_sandbox_wall_s": cost,
                             "verified_cost_samples": len(times), "failures": history["attempts"] - history["successes"]})
        return max(eligible, key=lambda row: (row["utility"], row["graph"]), default=None)


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("action", choices=("run", "compare"))
    parser.add_argument("--goal", type=Path, default=GOAL_FILE)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--desktop", action="store_true")
    args = parser.parse_args(argv)
    try:
        library = ObservedWorkflowLibrary(NotesMemory(args.db))
        goal = json.loads(args.goal.read_bytes())
        if args.action == "compare":
            result = library.compare(goal, load_catalog(), observe(args.runtime, args.desktop))
        else:
            result = library.run(goal, args.runtime, desktop=args.desktop)
    except (MemoryRefusal, PlanningError) as error:
        print(json.dumps({"status": "refused", "code": getattr(error, "code", "contract_refused")}))
        return 1
    except (OSError, KeyError, RuntimeError, sqlite3.Error, ValueError):
        print(json.dumps({"status": "refused", "code": "storage_or_input_unverified"}))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get("status") == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
