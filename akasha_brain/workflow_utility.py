"""Politique d'observation pour la bibliothèque de workflows, sans promotion."""

from math import isfinite
from statistics import median

from .memory import NOTES_SCOPE, read
from .memory_store import MemoryRefusal
from .memory_workflows import HIDDEN, WorkflowLibrary
from .retention import load_policy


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
            reliability = (history["successes"] + 1) / (history["attempts"] + 2)
            score = 0.6 * entry["score"] + 0.3 * reliability + 0.1 / (1 + cost)
            eligible.append({**entry, "utility": score, "median_sandbox_wall_s": cost,
                             "verified_cost_samples": len(times), "failures": history["attempts"] - history["successes"]})
        return max(eligible, key=lambda row: (row["utility"], row["graph"]), default=None)
