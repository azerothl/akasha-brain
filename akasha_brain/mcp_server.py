"""Accès MCP local à Notes, à la préparation de projet et à la génération d’images."""

import argparse
import ctypes
import os
from pathlib import Path
from queue import Empty
from threading import Lock
from typing import Any
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from .desktop_settings import app_directory, configured_runtime
from .desktop_tasks import NotesTasks, checked_task_diff, latest_steps, saved_task, test_counts
from .hardware_inventory import inventory
from .mcp_image import register_image_tools
from .mcp_project import register_project_tools
from .notes_repair import RbitnetPaths
from .planning import PlanningError


def create_server(tasks: NotesTasks, *, project: Path | None = None, image_runs: Path | None = None,
                  qualification_file: str | None = None, host_pilot: bool = False) -> MCPServer:
    if host_pilot:
        if project is None or qualification_file is not None:
            raise ValueError("Le pilote hôte exige un projet unique et son profil d’outils dédié.")
        server = MCPServer("Akasha Brain", instructions="Préparez et suivez un diff testé pour le projet autorisé.")
        register_project_tools(server, tasks, project, host_pilot=True)
        return server

    server = MCPServer(
        "Akasha Brain",
        instructions=("Inspectez le plan Notes et suivez le verdict par identifiant. "
                      "Pour un projet configuré, préparez un diff à examiner dans le desktop. "
                      "Pour une image, appelez image_start, image_status, puis image_result."),
    )
    start_lock = Lock()
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    def drain_updates() -> None:
        # Les agents relisent le rapport durable, publié à chaque étape du graphe.
        while True:
            try:
                tasks.updates.get_nowait()
            except Empty:
                return

    @server.tool(annotations=read_only, structured_output=True)
    def notes_plan() -> dict[str, Any]:
        """Retourne le graphe Notes installé et indique si Python portable est disponible."""
        return {"graph": tasks.plan,
                "runtime_ready": tasks.runtime is not None and (tasks.runtime / "python.exe").is_file()}

    @server.tool(annotations=read_only, structured_output=True)
    def hardware_inventory() -> dict[str, Any]:
        """Inventorie les composants Windows et compare les budgets des spécialistes."""
        return inventory()

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False), structured_output=True)
    def notes_start() -> dict[str, str]:
        """Lance le graphe Notes synthétique dans Windows Sandbox et retourne un identifiant de suivi."""
        drain_updates()
        with start_lock:
            if tasks.busy:
                raise ToolError("Un essai Notes de ce serveur est déjà en cours.")
            if tasks.runtime is None or not (tasks.runtime / "python.exe").is_file():
                raise ToolError("Configurez Python portable dans le desktop ou au lancement du serveur.")
            try:
                folder, record = tasks.start()
            except (OSError, RuntimeError, PlanningError) as error:
                raise ToolError("Le banc Notes n’a pas pu être lancé.") from error
        return {"task_id": folder.name, "status": record["status"]}

    @server.tool(annotations=read_only, structured_output=True)
    def notes_status(task_id: UUID) -> dict[str, Any]:
        """Relit le verdict, les étapes, les tests, SQLite et le diff vérifié d’un essai Notes."""
        drain_updates()
        folder = tasks.directory / str(task_id)
        if folder.resolve() != folder or any(not (folder / name).resolve().is_relative_to(folder)
                                               for name in ("task.json", "result/report.json")):
            raise ToolError("Identifiant de tâche Notes inconnu.")
        record = saved_task(folder)
        if record is None:
            raise ToolError("Identifiant de tâche Notes inconnu.")
        trace = latest_steps(record)
        result = {"task_id": str(task_id), "status": record["status"],
                  "steps": [{"id": step["id"], "status": trace.get(step["id"], {}).get("status", "waiting")}
                            for step in record["graph"]["steps"]]}
        if record["status"] in ("passed", "failed"):
            result["wall_s"] = record.get("wall_s")
            result["sandbox_stopped"] = record.get("sandbox_stopped")
            verification = trace.get("verify", {}).get("result", {})
            if counts := test_counts(verification):
                result["tests"] = {"passed": counts[0], "total": counts[1]}
            if "sqlite_verdict" in verification:
                result["sqlite"] = verification["sqlite_verdict"]
            if desktop := trace.get("verify_desktop", {}).get("result", {}).get("desktop"):
                result["desktop"] = desktop
            if diff := checked_task_diff(folder, trace.get("generate_diff", {})):
                result["verified_diff"] = diff
            if record["status"] == "failed":
                result["error"] = (record.get("error") or {}).get("code", "execution_failed")
        return result

    if project is not None:
        register_project_tools(server, tasks, project, qualification_file=qualification_file)
    elif qualification_file is not None:
        raise ValueError("La qualification documentaire exige un projet autorisé.")
    register_image_tools(server, tasks.scheduler, image_runs or app_directory() / "runs",
                         tasks.runtime, project.resolve() if project is not None else None)
    return server


def main() -> None:
    if os.name == "nt" and not os.environ.get("PROGRAMFILES"):
        # The SDK's minimal stdio environment omits this NVML driver lookup path.
        folder = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x26, None, 0, folder) == 0:
            os.environ["PROGRAMFILES"] = folder.value
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-runtime", type=Path, help="Dossier Python portable du bac")
    parser.add_argument("--runs", type=Path, default=app_directory() / "agent-runs", help="Historique des essais MCP")
    parser.add_argument("--image-runs", type=Path, help="Registre et cache des moteurs d’images")
    parser.add_argument("--project", type=Path, help="Projet unique autorisé pour la préparation MCP")
    parser.add_argument("--host-pilot", action="store_true", help="Expose uniquement les outils du pilote projet")
    parser.add_argument("--qualify-document-file", help="Fichier relatif unique autorisé pour le rejeu documentaire MCP")
    parser.add_argument("--rbitnet", type=Path, nargs=3, metavar=("BINAIRE", "GGUF", "TOKENIZER"),
                        help="Artefacts qualifiés de la réparation CPU")
    parser.add_argument("--rapidocr", action="store_true", help="Vérifier Notes après relance")
    args = parser.parse_args()
    if args.rapidocr and not args.rbitnet:
        parser.error("--rapidocr exige --rbitnet")
    runtime = args.python_runtime.resolve() if args.python_runtime else configured_runtime()
    repair = RbitnetPaths(*(path.resolve() for path in args.rbitnet)) if args.rbitnet else None
    tasks = NotesTasks(args.runs.resolve(), runtime, repair, args.rapidocr)
    try:
        server = create_server(tasks, project=args.project, image_runs=args.image_runs,
                               qualification_file=args.qualify_document_file, host_pilot=args.host_pilot)
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
