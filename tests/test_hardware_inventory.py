import json
from pathlib import Path

from akasha_brain import hardware_inventory as hardware


def test_cim_and_nvidia_discriminate_missing_partial_and_absent(monkeypatch):
    calls = []

    def run(command, **options):
        calls.append(command)
        if command[0] == Path("powershell.exe"):
            return 0, json.dumps({"cpu": [{"Name": "CPU", "NumberOfCores": None, "NumberOfLogicalProcessors": 8}],
                                  "ram": [{"TotalPhysicalMemory": 8 * 1024**3}], "gpu": [], "disks": None}).encode()
        return 0, b"GPU, 8192, [N/A], 42.1"

    monkeypatch.setattr(hardware, "run", run)
    report = hardware.cim_inventory(Path("powershell.exe"))
    assert [report[key]["status"] for key in ("cpu", "ram", "gpu", "disks")] == [
        "partial", "available", "absent", "unavailable"]
    assert hardware.nvidia_inventory(None)["status"] == "unavailable"
    assert hardware.nvidia_inventory(Path("nvidia-smi.exe"))["status"] == "partial"
    assert "Get-CimInstance" in calls[0][-1] and "Set-CimInstance" not in calls[0][-1]
    assert calls[1][1].startswith("--query-gpu=")
