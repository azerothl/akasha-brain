"""Modification bornée et approuvée de la luminosité d'un moniteur Windows."""

import argparse
from base64 import b64encode
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from time import sleep

from .project_cli import run
from .project_common import ProjectError

MINIMUM = 20


@dataclass(frozen=True)
class Monitor:
    instance: str
    current: int
    levels: tuple[int, ...]


def powershell(script: str) -> bytes:
    if os.name != "nt":
        raise ValueError("Cette opération nécessite Windows.")
    binary = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = "$ErrorActionPreference='Stop'\n[Console]::OutputEncoding=[Text.UTF8Encoding]::new()\n" + script
    code, data = run([binary, "-NoProfile", "-NonInteractive", "-Command", script])
    if code:
        raise OSError("Le fournisseur de luminosité Windows a refusé la sonde ou la commande.")
    return data


def read_monitor() -> Monitor:
    data = json.loads(powershell("""
$items = @(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness | Where-Object Active)
if ($items.Count -ne 1) { throw 'Expected exactly one supported active monitor' }
$items[0] | Select-Object InstanceName,CurrentBrightness,Level | ConvertTo-Json -Depth 3 -Compress
"""))
    return Monitor(data["InstanceName"], data["CurrentBrightness"], tuple(data["Level"]))


def set_monitor(instance: str, level: int) -> None:
    if type(level) is not int or not 0 <= level <= 100:
        raise ValueError("Valeur de luminosité invalide.")
    encoded = b64encode(instance.encode()).decode("ascii")
    powershell(f"""
$id = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}'))
$items = @(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods | Where-Object Active)
if ($items.Count -ne 1 -or $items[0].InstanceName -cne $id) {{ throw 'Monitor changed' }}
$result = Invoke-CimMethod -InputObject $items[0] -MethodName WmiSetBrightness -Arguments @{{Timeout=[uint32]0;Brightness=[byte]{level}}}
if ($result.ReturnValue -ne 0) {{ throw 'Brightness operation failed' }}
""")


def plan(monitor: Monitor, target: int) -> dict:
    if target < MINIMUM or target not in monitor.levels or monitor.current not in monitor.levels:
        raise ValueError(f"Choisissez une luminosité prise en charge entre {MINIMUM} et 100 %.")
    details = {"operation": "monitor_brightness", "scope": sha256(monitor.instance.encode()).hexdigest(),
               "before": monitor.current, "after": target}
    return {**details, "approval_sha256": sha256(json.dumps(details, sort_keys=True).encode()).hexdigest()}


def verify(read, expected: Monitor, target: int, pause) -> bool:
    for _ in range(3):
        current = read()
        if current.instance != expected.instance:
            return False
        if current.current == target:
            return True
        pause(.1)
    return False


def apply(target: int, approval: str, *, read=read_monitor, change=set_monitor, pause=sleep) -> dict:
    monitor = read()
    review = plan(monitor, target)
    if review["approval_sha256"] != approval:
        return {"status": "denied", "reason": "approval_required_or_state_changed"}
    if monitor.current == target:
        return {"status": "already_set", **review}
    try:
        change(monitor.instance, target)
        if verify(read, monitor, target, pause):
            return {"status": "verified", **review}
    except (OSError, ValueError, ProjectError):
        pass
    try:
        current = read()
        if current.instance != monitor.instance:
            return {"status": "unverified", "reason": "monitor_changed"}
        if current.current == monitor.current:
            return {"status": "failed_without_change", **review}
        change(monitor.instance, monitor.current)
        if verify(read, monitor, monitor.current, pause):
            return {"status": "rolled_back", **review}
    except (OSError, ValueError, ProjectError):
        pass
    return {"status": "unverified", "reason": "rollback_unverified", **review}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    preview = commands.add_parser("plan")
    preview.add_argument("percentage", type=int)
    execute = commands.add_parser("apply")
    execute.add_argument("percentage", type=int)
    execute.add_argument("--approve", required=True)
    args = parser.parse_args()
    try:
        result = (plan(read_monitor(), args.percentage) if args.operation == "plan"
                  else apply(args.percentage, args.approve))
    except (OSError, ValueError, ProjectError) as error:
        result = {"status": "unavailable", "message": str(error)}
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get("status") not in {None, "verified", "already_set"})


if __name__ == "__main__":
    raise SystemExit(main())
