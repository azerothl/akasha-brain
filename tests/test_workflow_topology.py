import pytest

from akasha_brain.memory import NotesMemory
from akasha_brain.memory_store import MemoryRefusal
from akasha_brain.memory_workflows import WorkflowLibrary
from akasha_brain.workflow_topology import Node, SimulationResult, bind_topology, replay

SOURCES = {
    "observe": Node("notes.form_ocr", "1.0.0", "model", "rapidocr-onnxruntime", 20),
    "resolve": Node("notes.restore_reference", "1.0.0", "solver", None, 20),
    "verify": Node("notes.verify", "1.0.0", "verifier", None, 20),
}
ALLOWED = {(node.capability_id, node.version) for node in SOURCES.values()}


@pytest.fixture
def library(tmp_path):
    memory = NotesMemory(tmp_path / "notes.sqlite")
    memory.initialize()
    result = WorkflowLibrary(memory)
    result.install()
    return result


def test_replay_parallel_excludes_writes_and_composes_deterministically(library):
    with pytest.raises(MemoryRefusal) as denied:
        bind_topology(library, "bounded-parallel.v1", {**SOURCES, "reference": SOURCES["resolve"]}, allowed=ALLOWED)
    assert denied.value.code == "permission_denied"
    plan = bind_topology(library, "bounded-parallel.v1", {**SOURCES, "reference": SOURCES["observe"]}, allowed=ALLOWED)
    first = replay(plan, lambda role, node, attempt: SimulationResult(True, 10, role))
    second = replay(plan, lambda role, node, attempt: SimulationResult(True, 10, role))
    assert first["trace"] == second["trace"]
    assert first["status"] == "verified" and first["estimated_execution_ms"] == 30


def test_conditional_verification_retries_once_and_respects_budget(library):
    plan = bind_topology(library, "verify-and-retry.v1", SOURCES, allowed=ALLOWED)
    result = replay(plan, lambda role, node, attempt:
                    SimulationResult(role != "verify" or attempt == 2, 10, role))
    assert result["status"] == "verified"
    assert result["estimated_execution_ms"] == 50
    assert [row["role"] for row in result["trace"]] == ["observe", "resolve", "verify", "resolve", "verify"]
    failed = replay(plan, lambda role, node, attempt: SimulationResult(True, 21, role))
    assert failed["status"] == "blocked" and len(failed["trace"]) == 1
    with pytest.raises(MemoryRefusal) as denied:
        bind_topology(library, "sequence.v1", SOURCES, allowed=set())
    assert denied.value.code == "permission_denied"
    library.rollback()
    with pytest.raises(MemoryRefusal) as disabled:
        bind_topology(library, "sequence.v1", SOURCES, allowed=ALLOWED)
    assert disabled.value.code == "memory_disabled"


@pytest.mark.parametrize(("role", "replacement"), [
    ("observe", SOURCES["resolve"]),
    ("resolve", SOURCES["observe"]),
    ("resolve", SOURCES["verify"]),
    ("verify", Node("tasks.verify", "1.0.0", "verifier", None, 20)),
])
def test_role_and_workflow_scope_must_match_even_when_capability_is_allowed(library, role, replacement):
    allowed = ALLOWED | {(replacement.capability_id, replacement.version)}
    with pytest.raises(MemoryRefusal) as denied:
        bind_topology(library, "sequence.v1", {**SOURCES, role: replacement}, allowed=allowed)
    assert denied.value.code == "topology_unavailable"


@pytest.mark.parametrize("invalid", [
    SimulationResult(True, 21, "too late"),
    SimulationResult(True, 10, "   "),
    SimulationResult(False, 10, ""),
    SimulationResult(True, True, "not a duration"),
    SimulationResult(1, 10, "not a boolean"),
    None,
])
def test_bad_verification_receipt_is_not_a_recoverable_rejection(library, invalid):
    plan = bind_topology(library, "verify-and-retry.v1", SOURCES, allowed=ALLOWED)

    def simulate(role, node, attempt):
        if role == "verify" and attempt == 1:
            return invalid
        return SimulationResult(True, 10, role)

    result = replay(plan, simulate)
    assert result["status"] == "blocked"
    assert [item["attempt"] for item in result["trace"]] == [1, 1, 1]
    assert result["trace"][-1]["verified"] is False


def test_recovery_stops_when_the_second_resolution_fails(library):
    plan = bind_topology(library, "verify-and-retry.v1", SOURCES, allowed=ALLOWED)
    result = replay(plan, lambda role, node, attempt:
                    SimulationResult(role != "verify" and attempt == 1, 10, role))
    assert result["status"] == "blocked"
    assert [(row["role"], row["attempt"]) for row in result["trace"]][-1] == ("resolve", 2)
