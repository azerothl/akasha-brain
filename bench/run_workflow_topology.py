"""Replay topology prototypes using synthetic receipts for the existing Notes contracts."""

import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from akasha_brain.memory import NotesMemory
from akasha_brain.memory_workflows import WorkflowLibrary
from akasha_brain.workflow_topology import Node, SimulationResult, bind_topology, replay

BINDINGS = {
    "observe": Node("notes.form_ocr", "1.0.0", "model", "rapidocr-onnxruntime", 250),
    "resolve": Node("notes.restore_reference", "1.0.0", "solver", None, 250),
    "verify": Node("notes.verify", "1.0.0", "verifier", None, 250),
}
CASES = (
    ("routine", "sequence.v1", False, 110),
    ("independent-observations", "bounded-parallel.v1", False, 120),
    ("recoverable-verification", "verify-and-retry.v1", True, 200),
)
DURATIONS = {"observe": 20, "reference": 30, "resolve": 40, "verify": 50}


def measure(library):
    results = {}
    for family, pattern, retry, expected in CASES:
        nodes = dict(BINDINGS)
        if pattern == "bounded-parallel.v1":
            nodes["reference"] = nodes["observe"]
        allowed = {(node.capability_id, node.version) for node in nodes.values()}

        def synthetic(role, node, attempt):
            verified = not (retry and role == "verify" and attempt == 1)
            return SimulationResult(verified, DURATIONS[role], f"{family}:{role}:{attempt}")

        compile_times = []
        replay_times = []
        for _ in range(10):
            start = perf_counter_ns()
            topology = bind_topology(library, pattern, nodes, allowed=allowed)
            compile_times.append((perf_counter_ns() - start) / 1e6)
            run = replay(topology, synthetic)
            if run["status"] != "verified" or run["estimated_execution_ms"] != expected:
                raise RuntimeError(f"Unexpected replay result for {family}")
            replay_times.append(run["observed_replay_ms"])
        results[family] = {"pattern": pattern, "configured_nodes": len(nodes), "runs": 10,
                           "compile_ms_median": round(median(compile_times), 3),
                           "simulated_replay_ms_median": round(median(replay_times), 3),
                           "estimated_critical_path_ms": run["estimated_execution_ms"],
                           "estimated_serial_receipts_ms": sum(row["duration_ms"] for row in run["trace"]),
                           "receipts": run["trace"]}
    return {"protocol": "workflow-topology-preview.v1", "results": results}


def main():
    with TemporaryDirectory(prefix="akasha-workflow-topology-") as work:
        memory = NotesMemory(Path(work) / "notes.sqlite")
        memory.initialize()
        library = WorkflowLibrary(memory)
        library.install()
        print(json.dumps(measure(library), indent=2))


if __name__ == "__main__":
    main()
