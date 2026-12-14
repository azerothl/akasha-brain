"""Préparation et lecture de propositions sur le projet autorisé au serveur MCP."""

from collections.abc import Callable
import anyio
import json
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import sleep
from typing import Any
from uuid import UUID, uuid4

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, StrictBool

from bench.run_guided_repair import write_report as publish_report
from contracts.akasha_contracts.errors import ErrorCode

from .desktop_tasks import NotesTasks
from .document_candidate import build as build_document, execute as execute_document
from .project import CODE_FILE_LIMIT, inspect_code, prepare, prepare_text, preview_proposal, project_file
from .project import check_current, expected_files, matches_application, validated_manifest
from .project_approval import action_key, application_state, expired
from .project_common import ProjectError, digest, project_scope
from .project_cli import inspect_git, search_project, status as cli_status
from . import meeting_minutes, whisper_pilot, whisper_recovery
from .planning import PlanningError


def write_report(folder: Path, report: dict) -> None:
    # On Windows another process reading the old status may briefly block
    # atomic replacement. Never rerun the sandbox or publish a partial file.
    for delay in (0.01, 0.03, 0.1, 0.25, 0.5):
        try:
            publish_report(folder, report)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33):
                raise
            sleep(delay)
    publish_report(folder, report)


def pilot_state(project: Path, review, report: dict) -> str:
    """Read the actual effect without ever renewing or replaying an approval."""
    encoded = (review.proposal / "proposal.json").read_bytes()
    manifest = validated_manifest(encoded)
    if (digest(encoded) != review.approval_sha256 or review.operation != "replace" or not review.test
            or manifest["validation"] != report.get("validation")
            or manifest["validation"].get("guest_exit_code") != 0x4700):
        raise ToolError("Le pilote exige un remplacement validé dans Windows Sandbox.")
    if application_state(review.proposal, action_key(manifest)) is not None:
        expected, absent = expected_files(manifest)
        return "applied" if matches_application(project, expected, absent) else "application_in_doubt"
    if expired(review.approval_expires_at):
        return "expired"
    try:
        check_current(project, manifest)
    except ProjectError:
        return "stale_target"
    return "awaiting_approval"


class DownloadConsent(BaseModel):
    autoriser: StrictBool


def register_project_tools(server: MCPServer, tasks: NotesTasks, project: Path, *,
                           qualification_file: str | None = None, host_pilot: bool = False) -> None:
    project = project.resolve(strict=True)
    scope = project_scope(project)
    directory = (tasks.directory / "projects").resolve()
    if directory.is_relative_to(project):
        raise ValueError("Le dossier de propositions MCP doit être situé hors du projet autorisé.")
    lock = Lock()
    active = None
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    def require_project() -> None:
        if project_scope(project) != scope:
            raise ToolError("Le dossier du projet autorisé a changé. Redémarrez le serveur avec le projet voulu.")

    def read_project(action: Callable[[], Any]) -> Any:
        try:
            require_project()
            return action()
        except (ProjectError, PlanningError) as error:
            raise ToolError(str(error)) from error
        except OSError as error:
            raise ToolError("Impossible de lire les fichiers du projet autorisé.") from error

    if qualification_file is not None:
        project_file(project, qualification_file)

        @server.tool(annotations=read_only, structured_output=True)
        def project_document_qualification(file: str, operation: str, parameters: dict[str, str]) -> dict[str, Any]:
            """Évalue une opération documentaire figée sur le fichier approuvé au lancement."""
            candidate = build_document(operation, source="synthetic-development")
            if candidate is None or file != qualification_file:
                return {"status": "denied", "reason": "scope_or_parameters"}
            result = read_project(lambda: execute_document(candidate, project, file, parameters,
                                                          allowed={qualification_file}))
            require_project()
            return result

    if not host_pilot and whisper_pilot.configured():
        audio_access = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)

        async def transcript(file: str, ctx: Context) -> dict[str, Any]:
            cancelled = Event()

            def checkpoint():
                if cancelled.is_set():
                    raise InterruptedError("Transcription annulée.")

            async def ask(review):
                caps = ctx.client_capabilities
                elicitation = caps.elicitation if caps else None
                if elicitation is None or (elicitation.url is not None and elicitation.form is None):
                    raise ToolError("Ce téléchargement exige un client MCP avec formulaire d’accord ou le bureau Akasha.")
                answer = await ctx.elicit(whisper_recovery.describe(review), DownloadConsent)
                if answer.action == "accept":
                    return "accept" if answer.data.autoriser else "decline"
                return answer.action

            def run():
                require_project()
                return whisper_pilot.transcribe(project, file, checkpoint,
                                                ask=lambda review: anyio.from_thread.run(ask, review))

            try:
                return await anyio.to_thread.run_sync(run, abandon_on_cancel=True)
            except (ProjectError, PlanningError, InterruptedError) as error:
                raise ToolError(str(error)) from error
            except OSError as error:
                raise ToolError("Impossible de lire le fichier ou de préparer le cache Whisper.") from error
            finally:
                cancelled.set()

        @server.tool(annotations=audio_access, structured_output=True)
        async def audio_transcribe(file: str, ctx: Context) -> dict[str, Any]:
            """Transcrit un WAV ou FLAC du projet. Chaque téléchargement exige un accord dans le client MCP."""
            return await transcript(file, ctx)

        @server.tool(annotations=audio_access, structured_output=True)
        async def audio_meeting_minutes(file: str, ctx: Context) -> dict[str, Any]:
            """Résume une réunion du projet avec décisions, actions, sources horodatées et attributions à vérifier."""
            result = await transcript(file, ctx)
            require_project()
            return meeting_minutes.analyze(result, file)

    def prepare_in_sandbox(folder: Path, target: str, replacement: bytes, test: str, runtime: Path,
                           inputs: tuple[str, ...]) -> None:
        with lock:
            write_report(folder, {"scope": scope, "status": "running"})
        try:
            require_project()
            with TemporaryDirectory(prefix="replacement-", dir=folder) as scratch:
                candidate = Path(scratch) / "candidate.txt"
                candidate.write_bytes(replacement)
                proposal = prepare(project, folder / "proposal", target, candidate, test, runtime,
                                   inputs=inputs, input_byte_limit=CODE_FILE_LIMIT)
        except ProjectError as error:
            detail = {"code": error.error.code.value, "message": error.error.message}
            if "guest_exit_code" in error.error.details:
                detail["guest_exit_code"] = error.error.details["guest_exit_code"]
            result = {"status": "failed", "error": detail}
        except TimeoutExpired as error:
            detail = {
                "code": ErrorCode.ENVIRONMENT_OBSERVATION_FAILED.value,
                "message": "Windows Sandbox indisponible. Une commande de validation a dépassé son délai.",
                "timeout_s": error.timeout,
            }
            if isinstance(error.cmd, (list, tuple)) and len(error.cmd) >= 2:
                executable, operation = error.cmd[:2]
                if executable == "wsb.exe" and operation in ("list", "start", "connect", "share", "exec", "stop"):
                    detail["sandbox_operation"] = operation
            result = {"status": "failed", "error": detail}
        except Exception as error:
            result = {"status": "failed", "error": {"code": ErrorCode.ENVIRONMENT_OBSERVATION_FAILED.value,
                                                   "message": "La préparation dans Windows Sandbox a échoué.",
                                                   "error_type": type(error).__name__}}
        else:
            result = {key: proposal[key] for key in ("status", "validation", "wall_s")}
        with lock:
            write_report(folder, {"scope": scope, **result})

    @server.tool(annotations=read_only, structured_output=True)
    def project_inspect(file: str, first_line: int = 1, limit: int = 80) -> dict[str, Any]:
        """Lit une fenêtre de code UTF-8 dans un fichier relatif du projet autorisé."""
        return read_project(lambda: inspect_code(project, [file], first_line=first_line, limit=limit))

    @server.tool(annotations=read_only, structured_output=True)
    def project_find_text(file: str, query: str, first_line: int = 1, limit: int = 80) -> dict[str, Any]:
        """Cherche du texte littéral avec numéros de ligne dans un fichier autorisé."""
        return read_project(lambda: inspect_code(project, [file], contains=query, first_line=first_line, limit=limit))

    @server.tool(annotations=read_only, structured_output=True)
    def project_search(query: str, limit: int = 80) -> dict[str, Any]:
        """Recherche un texte littéral dans les fichiers admissibles du projet."""
        return read_project(lambda: search_project(project, query, limit=limit))

    @server.tool(annotations=read_only, structured_output=True)
    def project_git(operation: str, file: str | None = None) -> dict[str, str]:
        """Examine git status, le résumé du diff ou le diff d'un fichier autorisé."""
        return read_project(lambda: {"output": inspect_git(project, operation, file)})

    @server.tool(annotations=read_only, structured_output=True)
    def project_cli_status() -> dict[str, Any]:
        """Indique la disponibilité et les versions des CLI déclarées."""
        return read_project(lambda: {"tools": cli_status(project, tasks.runtime)})

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False), structured_output=True)
    def project_prepare_text(file: str, text: str, search: str | None = None,
                             all_occurrences: bool = False) -> dict[str, Any]:
        """Prépare un diff texte à approuver dans le bureau. Sans recherche, propose la création d'un fichier."""
        folder = directory / str(uuid4())
        result = read_project(lambda: prepare_text(project, folder / "proposal", file, text,
                                                   search=search, all_occurrences=all_occurrences))
        write_report(folder, {"scope": scope, **result})
        return result

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=False, openWorldHint=False), structured_output=True)
    def project_prepare(target: str, replacement: str, test: str, inputs: list[str] | None = None) -> dict[str, str]:
        """Teste un remplacement UTF-8 dans Windows Sandbox et renvoie son identifiant de suivi."""
        nonlocal active
        selected = tuple(inputs or ())
        try:
            content = replacement.encode("utf-8")
        except UnicodeEncodeError as error:
            raise ToolError("Le remplacement doit être un texte UTF-8 valide.") from error
        if len(selected) > 30 or len(content) > CODE_FILE_LIMIT:
            raise ToolError("Limite de préparation dépassée pour les fichiers ou le texte du remplacement.")
        names = (target, test, *selected)
        if len({name.casefold() for name in names}) != len(names):
            raise ToolError("Le fichier cible, le test et les entrées doivent avoir des chemins distincts.")
        runtime = tasks.runtime
        if runtime is None or not (runtime / "python.exe").is_file():
            raise ToolError("Windows Sandbox indisponible. Configurez le dossier Python portable pour préparer un projet.")
        with lock:
            if active is not None and not active.done():
                raise ToolError("Une préparation de projet est déjà en cours.")
            read_project(lambda: [project_file(project, name) for name in names])
            folder = directory / str(uuid4())
            try:
                folder.mkdir(parents=True)
                write_report(folder, {"scope": scope, "status": "waiting"})
            except OSError as error:
                raise ToolError("Impossible de créer le dossier de la proposition.") from error
            active = tasks.submit_project(lambda: prepare_in_sandbox(folder, target, content, test, runtime, selected))
        return {"proposal_id": folder.name, "status": "waiting"}

    @server.tool(annotations=read_only, structured_output=True)
    def project_status(proposal_id: UUID) -> dict[str, Any]:
        """Relit le verdict de préparation et le diff à examiner dans l’interface Windows."""
        folder = directory / str(proposal_id)
        proposal = folder / "proposal"

        def read() -> dict[str, Any]:
            names = ("report.json", "proposal/proposal.json", "proposal/proposal.diff")
            if folder.resolve() != folder or any(not (folder / name).resolve().is_relative_to(folder) for name in names):
                raise ToolError("Identifiant de proposition inconnu.")
            try:
                with lock:
                    record = json.loads((folder / "report.json").read_bytes())
            except (OSError, ValueError) as error:
                raise ToolError("Identifiant de proposition inconnu.") from error
            if record.pop("scope", None) != scope:
                raise ToolError("Identifiant de proposition inconnu.")
            if host_pilot:
                record["project_path"] = str(project)
            if record["status"] == "awaiting_approval":
                review = preview_proposal(project, proposal)
                if host_pilot:
                    record["application_status"] = pilot_state(project, review, record)
                record.update(proposal_path=str(review.proposal), file=review.target, test=review.test,
                              verified_diff=review.diff, diff_sha256=digest(review.diff.encode("utf-8")),
                              approval_expires_at=review.approval_expires_at.isoformat())
            return {"proposal_id": str(proposal_id), **record}

        return read_project(read)

    if host_pilot:
        for name in ("project_find_text", "project_search", "project_git", "project_cli_status",
                     "project_prepare_text"):
            server.remove_tool(name)
