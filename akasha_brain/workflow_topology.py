"""Opt-in compilation and simulation of versioned workflow patterns."""

from collections.abc import Mapping
from dataclasses import dataclass
from time import perf_counter
from types import MappingProxyType

from .memory_store import MemoryRefusal

PATTERNS = {
    "sequence.v1": (("observe",), ("resolve",), ("verify",)),
    "bounded-parallel.v1": (("observe", "reference"), ("resolve",), ("verify",)),
    "verify-and-retry.v1": (("observe",), ("resolve",), ("verify",)),
}
CONDITIONAL = "verify-and-retry.v1"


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


def bind(pattern: str, nodes: dict[str, Node], catalog: dict, *, allowed: set[tuple[str, str]]) -> BoundTopology:
    waves = PATTERNS.get(pattern)
    if waves is None or {role for wave in waves for role in wave} != nodes.keys():
        raise MemoryRefusal("topology_unavailable", "Topologie ou rôles non reconnus.")
    for wave in waves:
        for role in wave:
            node = nodes[role]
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
            if role == "verify" and manifest["kind"] != "verifier":
                raise MemoryRefusal("topology_unavailable", "Un vérificateur déclaré est requis.")
    return BoundTopology(pattern, waves, MappingProxyType(dict(nodes)))


def replay(topology: BoundTopology, observe) -> dict:
    """Replay trusted simulation receipts without invoking agents or tools."""
    began = perf_counter()
    traces = []

    def record(wave, attempt):
        receipts = []
        for role in wave:
            node = topology.nodes[role]
            sample = observe(role, node, attempt)
            valid_duration = type(sample.elapsed_ms) is int and 0 <= sample.elapsed_ms <= node.wall_ms
            verified = sample.verified is True and valid_duration and isinstance(sample.receipt, str) and bool(sample.receipt)
            duration = sample.elapsed_ms if valid_duration else node.wall_ms
            traces.append({"role": role, "attempt": attempt, "verified": verified,
                           "duration_ms": duration, "receipt": sample.receipt})
            receipts.append(traces[-1])
        return all(item["verified"] for item in receipts), max(item["duration_ms"] for item in receipts)

    status, estimated_ms = "verified", 0
    for wave in topology.waves:
        verified, elapsed = record(wave, 1)
        estimated_ms += elapsed
        if not verified:
            status = "blocked"
            if wave == ("verify",) and topology.id == CONDITIONAL:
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
