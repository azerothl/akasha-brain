import json
import os
from pathlib import Path

import pytest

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


@pytest.mark.skipif(os.name != "nt", reason="Nécessite l’API native de mémoire Windows")
def test_native_ram_keeps_unavailable_cim_visible_and_diagnoses_specialists(monkeypatch):
    monkeypatch.setattr(hardware, "cim_inventory", lambda _: {
        key: hardware.observation(source, None) for key, (source, _) in hardware.PROBES.items()
    })
    monkeypatch.setattr(hardware, "executable", lambda _: None)
    monkeypatch.setattr(hardware, "pnp_inventory", lambda _: hardware.observation("PnPUtil", None))
    monkeypatch.setattr(hardware, "windows_volumes", lambda _: hardware.observation("System.IO.DriveInfo", None))
    report = hardware.inventory()
    probes = report["probes"]
    assert probes["ram"]["status"] == "unavailable"
    assert probes["ram_fallback"]["source"] == "GlobalMemoryStatusEx"
    assert probes["ram_fallback"]["items"][0]["TotalPhysicalMemory"] > 0
    assert any(engine["status"] in {"ram_sufficient", "insufficient_ram"} for engine in report["specialists"])


def test_pnp_output_keeps_only_inventory_fields_and_rejects_text_output(monkeypatch):
    rows = b"InstanceId,DeviceDescription,ClassName,Status\nserial-123,Screen,Monitor,Started\n"
    binary = Path("pnputil.exe")
    calls = []

    def run(command):
        calls.append(command)
        return 0, rows

    monkeypatch.setattr(hardware, "run", run)
    assert hardware.pnp_inventory(binary) == {"source": "PnPUtil", "status": "available",
        "items": [{"Name": "Screen", "PNPClass": "Monitor", "Status": "Started"}]}
    assert calls == [[binary, "/enum-devices", "/connected", "/format", "csv"]]
    rows = b"pnputil usage text"
    assert hardware.pnp_inventory(binary)["status"] == "unavailable"
