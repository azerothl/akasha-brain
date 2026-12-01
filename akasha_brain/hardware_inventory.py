"""Inventaire Windows en lecture seule avec provenance et état de chaque sonde."""

import csv
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import platform

from .model_resources import MIB, WindowsMemory
from .project_cli import executable, run
from .project_common import ProjectError
from .specialist_registry import active_specialists

PROBES = {
    "cpu": ("Win32_Processor", ("Name", "NumberOfCores", "NumberOfLogicalProcessors")),
    "ram": ("Win32_ComputerSystem", ("TotalPhysicalMemory",)),
    "gpu": ("Win32_VideoController", ("Name", "DriverVersion")),
    "disks": ("Win32_DiskDrive", ("Model", "Size", "InterfaceType")),
    "devices": ("Win32_PnPEntity", ("Name", "PNPClass", "Status")),
}
DEVICE_LIMIT = 128


def observation(source: str, rows: list[dict] | None, *, partial: bool = False) -> dict:
    state = "unavailable" if rows is None else "absent" if not rows else "partial" if partial else "available"
    return {"source": source, "status": state, "items": rows or []}


def cim_inventory(powershell: Path | None) -> dict:
    commands = ["$ErrorActionPreference = 'Stop'", "[Console]::OutputEncoding = [Text.UTF8Encoding]::new()",
                "$result = [ordered]@{}"]
    for key, (provider, fields) in PROBES.items():
        commands += [
            f"try {{ $result.{key} = @(Get-CimInstance -ClassName {provider} -OperationTimeoutSec 3 "
            f"| Select-Object -Property {','.join(fields)} -First {DEVICE_LIMIT + 1}) }} "
            f"catch {{ $result.{key} = $null }}",
        ]
    commands.append("$result | ConvertTo-Json -Depth 4 -Compress")
    payload = {}
    if powershell is not None:
        try:
            code, data = run([powershell, "-NoProfile", "-NonInteractive", "-Command", "\n".join(commands)], timeout=18)
            if code == 0:
                payload = json.loads(data.decode("utf-8-sig"))
        except (OSError, ProjectError, ValueError):
            pass
    report = {}
    for key, (source, properties) in PROBES.items():
        rows = payload.get(key)
        partial = rows is not None and (len(rows) > DEVICE_LIMIT
                                       or any(row.get(field) is None for row in rows for field in properties))
        report[key] = observation(source, rows[:DEVICE_LIMIT] if rows is not None else None, partial=partial)
    return report


def nvidia_inventory(binary: Path | None) -> dict:
    if binary is None:
        return observation("nvidia-smi", None)
    try:
        code, output = run([binary, "--query-gpu=name,memory.total,memory.free,driver_version",
                            "--format=csv,noheader,nounits"])
        text = output.decode("utf-8", errors="replace").strip()
        if text == "No devices were found":
            return observation("nvidia-smi", [])
        if code:
            return observation("nvidia-smi", None)
        rows = []
        for columns in csv.reader(text.splitlines(), skipinitialspace=True):
            if len(columns) != 4:
                return observation("nvidia-smi", rows, partial=True) if rows else observation("nvidia-smi", None)
            name, total, free, driver = (item.strip() for item in columns)
            rows.append({"name": name, "total_mib": int(total) if total.isdecimal() else None,
                         "free_mib": int(free) if free.isdecimal() else None, "driver": driver})
        return observation("nvidia-smi", rows, partial=any(
            row["total_mib"] is None or row["free_mib"] is None for row in rows))
    except (OSError, ProjectError, ValueError):
        return observation("nvidia-smi", None)


def windows_ram() -> dict:
    source = "GlobalMemoryStatusEx"
    status = WindowsMemory(length=ctypes.sizeof(WindowsMemory))
    try:
        measure = ctypes.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx
        measure.argtypes = (ctypes.POINTER(WindowsMemory),)
        measure.restype = wintypes.BOOL
        if measure(ctypes.byref(status)) and status.total_physical:
            return observation(source, [{"TotalPhysicalMemory": status.total_physical}])
    except (AttributeError, OSError):
        return observation(source, None)
    return observation(source, None)


def windows_cpu() -> dict:
    name = platform.processor()
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            label, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            if isinstance(label, str):
                name = label
    except (ImportError, OSError):
        pass
    processors = os.cpu_count()
    rows = [{"Name": name.strip() or None, "NumberOfLogicalProcessors": processors}]
    return observation("Windows processor and logical CPU count", rows if name or processors else None, partial=True)


def windows_volumes(powershell: Path) -> dict:
    source = "System.IO.DriveInfo"
    script = """$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
$volumes = @([System.IO.DriveInfo]::GetDrives() | Where-Object DriveType -eq Fixed | ForEach-Object {
    try { $size = if ($_.IsReady) { $_.TotalSize } else { $null } } catch { $size = $null }
    [ordered]@{Name = $_.Name; TotalSize = $size}
})
ConvertTo-Json -InputObject $volumes -Compress
"""
    try:
        code, raw = run([powershell, "-NoProfile", "-NonInteractive", "-Command", script])
        rows = json.loads(raw.decode("utf-8-sig")) if code == 0 else None
        if not isinstance(rows, list):
            return observation(source, None)
        return observation(source, rows[:DEVICE_LIMIT], partial=True)
    except (OSError, ValueError, ProjectError):
        return observation(source, None)


def pnp_inventory(binary: Path) -> dict:
    source = "PnPUtil"
    fields = {"DeviceDescription": "Name", "ClassName": "PNPClass", "Status": "Status"}
    try:
        code, data = run([binary, "/enum-devices", "/connected", "/format", "csv"])
        if code:
            return observation(source, None)
        try:
            decoded = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            decoded = data.decode(f"cp{ctypes.windll.kernel32.GetOEMCP()}")
        parser = csv.DictReader(decoded.splitlines())
        if not fields.keys() <= set(parser.fieldnames or ()):
            return observation(source, None)
        rows = [{target: (row.get(field) or "").strip() or None for field, target in fields.items()}
                for row in parser]
        partial = len(rows) > DEVICE_LIMIT or any(None in row.values() for row in rows)
        return observation(source, rows[:DEVICE_LIMIT], partial=partial)
    except (OSError, AttributeError, LookupError, ValueError, csv.Error, ProjectError):
        return observation(source, None)


def inventory() -> dict:
    windows = os.name == "nt"
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    powershell = system / "WindowsPowerShell/v1.0/powershell.exe" if windows else None
    probes = cim_inventory(powershell)
    probes["nvidia"] = nvidia_inventory(executable("nvidia-smi") if windows else None)
    if windows:
        if probes["cpu"]["status"] == "unavailable":
            probes["cpu_fallback"] = windows_cpu()
        if probes["disks"]["status"] == "unavailable":
            probes["volumes_fallback"] = windows_volumes(powershell)
        if probes["devices"]["status"] == "unavailable":
            probes["devices_fallback"] = pnp_inventory(system / "pnputil.exe")
    totals = [row["TotalPhysicalMemory"] for row in probes["ram"]["items"]
              if type(row.get("TotalPhysicalMemory")) is int and row["TotalPhysicalMemory"] > 0]
    if windows and not totals:
        fallback = probes["ram_fallback"] = windows_ram()
        totals = [row["TotalPhysicalMemory"] for row in fallback["items"]]
    ram = totals[0] // MIB if totals else None
    # These engines require CUDA. Other entries are evaluated on their declared RAM budget.
    cuda = {"qwen3-tts-vivian-fr": 6144, "image-sd-turbo": None}
    gpu_memory = [row["total_mib"] for row in probes["nvidia"]["items"] if row["total_mib"] is not None]
    specialists = []
    for item in active_specialists():
        status = "unknown" if ram is None else "insufficient_ram" if ram < item.ram_mib else "ram_sufficient"
        required_gpu = cuda.get(item.id)
        if required_gpu is not None and status == "ram_sufficient":
            status = ("unknown" if not gpu_memory else "insufficient_vram" if max(gpu_memory) < required_gpu
                      else "ram_and_vram_sufficient")
        if item.id == "image-sd-turbo" and status == "ram_sufficient":
            status = "runtime_to_verify"
        specialists.append({"id": item.id, "minimum_ram_mib": item.ram_mib, "required_vram_mib": required_gpu,
                            "status": status})
    return {"platform": "windows" if windows else os.name, "probes": probes, "specialists": specialists}
