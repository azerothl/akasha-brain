"""Rejouer le pilote MCP local sur le projet jetable fourni avec Brain."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from akasha_brain.desktop_settings import configured_runtime


async def replay(runtime: Path) -> int:
    repository = Path(__file__).resolve().parents[1]
    directory = Path(tempfile.mkdtemp(prefix="akasha-host-pilot-"))
    project = directory / "project"
    shutil.copytree(repository / "examples" / "host-pilot", project)
    target = project / "value.py"
    original = target.read_bytes()
    (directory / "outside.py").write_text("outside\n", encoding="utf-8")
    server = StdioServerParameters(
        command=sys.executable,
        args=[
            str(repository / "scripts" / "akasha-mcp.py"),
            "--host-pilot", "--project", str(project), "--runs", str(directory / "runs"),
            "--python-runtime", str(runtime),
        ],
    )

    async with stdio_client(server) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        tools = sorted(tool.name for tool in (await client.list_tools()).tools)
        if tools != ["project_inspect", "project_prepare", "project_status"]:
            raise RuntimeError(f"Catalogue du pilote inattendu. {tools}")
        inspected = await client.call_tool("project_inspect", {"file": "value.py"})
        if inspected.is_error or "VALUE = 1" not in str(inspected.structured_content):
            raise RuntimeError("Inspection du fichier de test impossible.")
        outside = await client.call_tool("project_inspect", {"file": "../outside.py"})
        if not outside.is_error:
            raise RuntimeError("Le serveur a autorisé une lecture hors projet.")
        prepared = await client.call_tool("project_prepare", {
            "target": "value.py", "replacement": "VALUE = 2\n",
            "test": "check.py", "inputs": ["context.txt"],
        })
        if prepared.is_error or not prepared.structured_content:
            raise RuntimeError(f"Impossible de créer la proposition. {prepared.content}")
        params = {"proposal_id": prepared.structured_content["proposal_id"]}
        result = prepared.structured_content
        try:
            async with asyncio.timeout(240):
                while True:
                    status = await client.call_tool("project_status", params)
                    if status.is_error or not status.structured_content:
                        raise RuntimeError(f"Lecture du verdict impossible. {status.content}")
                    result = status.structured_content
                    if result["status"] not in {"waiting", "running"}:
                        break
                    await asyncio.sleep(0.5)
        except TimeoutError:
            print(json.dumps({
                "project": str(project),
                "report_path": str(directory / "runs" / "projects" / params["proposal_id"] / "report.json"),
                **params,
                "status": "client_timeout",
                "last_server_status": result["status"],
                "source_unchanged": target.read_bytes() == original,
            }, indent=2))
            return 1

    async with stdio_client(server) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        recovered = await client.call_tool("project_status", params)
        if recovered.is_error or recovered.structured_content != result:
            raise RuntimeError("Le verdict a changé après reconnexion.")

    if target.read_bytes() != original:
        raise RuntimeError("La préparation a modifié la cible avant approbation.")
    if result["status"] == "awaiting_approval":
        diff = result["verified_diff"].encode("utf-8")
        if hashlib.sha256(diff).hexdigest() != result["diff_sha256"]:
            raise RuntimeError("L'empreinte du diff ne correspond pas au contenu.")
    print(json.dumps({
        "project": str(project),
        "source_unchanged": True,
        "reconnection_matches": True,
        **result,
    }, indent=2))
    return int(result["status"] != "awaiting_approval")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-runtime", type=Path, default=configured_runtime())
    args = parser.parse_args()
    runtime = args.python_runtime
    if runtime is None or not (runtime / "python.exe").is_file():
        parser.error("Configurez le Python portable dans Akasha Brain ou indiquez --python-runtime.")
    return asyncio.run(replay(runtime.resolve()))


if __name__ == "__main__":
    raise SystemExit(main())
