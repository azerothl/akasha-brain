"""Opt-in compilation and simulation of versioned workflow patterns."""

from collections.abc import Mapping
from dataclasses import dataclass
from time import perf_counter
from types import MappingProxyType

from .memory_store import MemoryRefusal
from .memory_workflows import WorkflowLibrary
from .planning import ENVIRONMENT, GRAPH, RBITNET_OCR_GRAPH, load_catalog

PATTERNS = MappingProxyType({
    "sequence.v1": (("observe",), ("resolve",), ("verify",)),
    "bounded-parallel.v1": (("observe", "reference"), ("resolve",), ("verify",)),
    "verify-and-retry.v1": (("observe",), ("resolve",), ("verify",)),
})
CONDITIONAL = "verify-and-retry.v1"

# Reuse the versioned roles from the Notes plans. OCR is a read-only
# observation in this preview, not interchangeable with a repair model.
STAGES = {(capability, version): stage for graph in (GRAPH, RBITNET_OCR_GRAPH)
          for _, stage, capability, version, _ in graph}
STAGES[("notes.form_ocr", "1.0.0")] = "observe"
ROLE_STAGES = {"observe": "observe", "reference": "observe", "resolve": "edit", "verify": "test"}


@dataclass(frozen=True)
class Node:
    capability_id: str
    version: str
    contract: str
    engine: str | None
    wall_ms: int


@dataclass(frozen=True)
class SimulationResult:
    verified: bool
    elapsed_ms: int
    receipt: str


@dataclass(frozen=True)
class BoundTopology:
    id: str
    waves: tuple[tuple[str, ...], ...]
    nodes: Mapping[str, Node]


def bind_topology(library: WorkflowLibrary, pattern: str, nodes: dict[str, Node], *,
                  allowed: set[tuple[str, str]]) -> BoundTopology:
    """Compile a preview without altering the frozen workflow implementation."""
    with library.memory.access() as (control, _):
        if not library.active(control)["memory_enabled"]:
            raise MemoryRefusal("memory_disabled", "La bibliothèque de mémoire est désactivée.")
    catalog = load_catalog()
    waves = PATTERNS.get(pattern)
    if waves is None or {role for wave in waves for role in wave} != nodes.keys():
        raise MemoryRefusal("topology_unavailable", "Topologie ou rôles non reconnus.")
    for wave in waves:
        for role in wave:
            node = nodes[role]
            if not isinstance(node, Node):
                raise MemoryRefusal("topology_unavailable", "Déclaration de nœud invalide.")
            key = node.capability_id, node.version
            entry = catalog.get(key)
            if entry is None or key not in allowed:
                raise MemoryRefusal("permission_denied", "Capacité indisponible ou hors des autorisations.")
            manifest = entry["manifest"]
            sandbox = manifest.get("sandbox", {})
            permissions = manifest["permissions"]
            if (sandbox.get("network_egress") is not False or permissions.get("network")
                    or node.contract != manifest["kind"]
                    or node.engine != manifest.get("resource_profile", {}).get("engine_id")
                    or type(node.wall_ms) is not int or not 1 <= node.wall_ms <= 60000):
                raise MemoryRefusal("topology_unavailable", "Contrat ou budget de nœud incompatible.")
            if len(wave) > 1 and (permissions.get("writes") or manifest["side_effects"] != "none"):
                raise MemoryRefusal("permission_denied", "Une vague parallèle exige des nœuds sans effet.")
            if (entry.get("evaluation", {}).get("environment_id") != ENVIRONMENT
                    or STAGES.get(key) != ROLE_STAGES[role]
                    or (role == "verify" and manifest["kind"] != "verifier")):
                raise MemoryRefusal("topology_unavailable", "Rôle ou environnement de capacité incompatible.")
    return BoundTopology(pattern, waves, MappingProxyType(dict(nodes)))


def replay(topology: BoundTopology, observe) -> dict:
    """Replay trusted simulation receipts without invoking agents or tools."""
    if topology.id not in PATTERNS or topology.waves != PATTERNS[topology.id]:
        raise MemoryRefusal("topology_unavailable", "Recette de rejeu non reconnue.")
    began = perf_counter()
    traces = []

    def record(wave, attempt):
        receipts = []
        for role in wave:
            node = topology.nodes[role]
            sample = observe(role, node, attempt)
            valid = (isinstance(sample, SimulationResult) and type(sample.verified) is bool
                     and type(sample.elapsed_ms) is int and 0 <= sample.elapsed_ms <= node.wall_ms
                     and isinstance(sample.receipt, str) and bool(sample.receipt.strip()))
            # An invalid receipt consumes the full allowance and cannot trigger
            # another attempt. Only an explicit, well-formed rejection may do so.
            traces.append({"role": role, "attempt": attempt, "verified": valid and sample.verified,
                           "duration_ms": sample.elapsed_ms if valid else node.wall_ms,
                           "receipt": sample.receipt if valid else None})
            receipts.append(traces[-1])
        return all(item["verified"] for item in receipts), max(item["duration_ms"] for item in receipts)

    status, estimated_ms = "verified", 0
    for wave in topology.waves:
        verified, elapsed = record(wave, 1)
        estimated_ms += elapsed
        if not verified:
            status = "blocked"
            if wave == ("verify",) and topology.id == CONDITIONAL and traces[-1]["receipt"] is not None:
                for role in ("resolve", "verify"):
                    verified, elapsed = record((role,), 2)
                    estimated_ms += elapsed
                    if not verified:
                        break
                if verified:
                    status = "verified"
            break
    return {"status": status, "estimated_execution_ms": estimated_ms, "observed_replay_ms": (perf_counter() - began) * 1000,
            "trace": traces}
