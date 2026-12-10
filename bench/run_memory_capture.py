"""Compare explicit fact capture with the existing SQLite memory."""

from argparse import ArgumentParser
from datetime import datetime, timezone
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import json
import os
import subprocess
import sys
import tracemalloc

from akasha_brain.conversation_memory import ConversationMemory
from akasha_brain.conversation_sessions import SessionStore


def p95(samples):
    return round(sorted(samples)[ceil(len(samples) * 0.95) - 1], 3)


def peak_resident_bytes() -> int:
    if os.name != "nt":
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024

    import ctypes as ct
    from ctypes import wintypes

    class Counters(ct.Structure):
        _fields_ = [
            ("size", wintypes.DWORD), ("faults", wintypes.DWORD),
            *((name, ct.c_size_t) for name in (
                "peak_resident", "resident", "peak_paged", "paged", "peak_nonpaged", "nonpaged",
                "pagefile", "peak_pagefile",
            )),
        ]

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ct.POINTER(Counters), wintypes.DWORD]
    kernel.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    stats = Counters()
    stats.size = ct.sizeof(stats)
    if not kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ct.byref(stats), stats.size):
        raise ct.WinError(ct.get_last_error())
    return stats.peak_resident


def measure(directory: Path, capture: bool) -> dict:
    clock = lambda: datetime(2026, 12, 1, tzinfo=timezone.utc)
    sessions = SessionStore(directory / "sessions.sqlite", clock=clock)
    session = sessions.create()
    memory = ConversationMemory.from_sessions(sessions, capture_events=capture)
    writes, reads = [], []
    hits = 0
    tracemalloc.start()
    try:
        for index in range(60):
            name, value = f"synthetic preference {index:02}", f"project choice {index:02}"
            start = perf_counter_ns()
            memory.record(sessions, session, name, value)
            writes.append((perf_counter_ns() - start) / 1e6)
        for index in range(60):
            name, value = f"synthetic preference {index:02}", f"project choice {index:02}"
            start = perf_counter_ns()
            result = memory.recall(sessions, session, name)
            reads.append((perf_counter_ns() - start) / 1e6)
            hits += len(result) == 1 and result[0]["value"] == value
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    status = memory.capture_status()
    assert status == {"events": 60 if capture else 0, "last_sequence": 60 if capture else 0, "integrity": True}
    return {"facts": 60, "recall_exact": hits, "write_ms_median": round(median(writes), 3),
            "write_ms_p95": p95(writes), "recall_ms_p95": p95(reads), "python_heap_peak_bytes": peak,
            "process_peak_resident_bytes": peak_resident_bytes(), "sqlite_data_bytes": memory.path.stat().st_size,
            "model_calls": 0, "embedding_calls": 0}


def main():
    parser = ArgumentParser(description="Compare opt-in capture against the same local fact store.")
    parser.add_argument("--arm", choices=("baseline", "capture"), help="Measure one arm in this process.")
    args = parser.parse_args()
    if args.arm:
        with TemporaryDirectory(prefix="akasha-capture-") as work:
            arm = measure(Path(work), args.arm == "capture")
        print(json.dumps(arm))
        return int(arm["recall_exact"] != arm["facts"])
    result = {}
    for arm in ("baseline", "capture"):
        payload = subprocess.check_output(
            [sys.executable, "-B", "-m", "bench.run_memory_capture", "--arm", arm], timeout=120,
        )
        result[arm] = json.loads(payload)
    print(json.dumps({"protocol": "explicit-memory-capture.v1", "results": result}, indent=2))
    return int(any(arm["recall_exact"] != arm["facts"] for arm in result.values()))


if __name__ == "__main__":
    raise SystemExit(main())
