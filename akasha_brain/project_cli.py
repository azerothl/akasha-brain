"""Adaptateurs CLI déclarés pour les opérations locales en lecture seule."""

from dataclasses import dataclass
from itertools import islice
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryFile
from threading import Event, Timer
from time import monotonic

from contracts.akasha_contracts.errors import ErrorCode

from .desktop_settings import app_directory
from .project import CODE_COLUMN_LIMIT, CODE_FILE_LIMIT, CODE_LINE_LIMIT, PRIVATE_KEY, project_file, project_input
from .project_check import ordinary_directory, project_sources
from .project_common import ProjectError, reject

TIMEOUT = 5
OUTPUT_LIMIT = 128 * 1024


@dataclass(frozen=True)
class CLI:
    command: str
    minimum: tuple[int, ...]
    operations: tuple[str, ...]
    fallback: str | None
    sandbox: bool = False


CLI_REGISTRY = (
    CLI("rg", (13, 0), ("project.search",), "python"),
    CLI("git", (2, 30), ("project.git_status", "project.git_diff"), None),
    CLI("python", (3, 11), ("project.test.python",), None, sandbox=True),
    CLI("node", (20, 0), ("project.test.node",), None, sandbox=True),
)
RG, GIT, _, _ = CLI_REGISTRY
RG_ARGS = ("--no-config", "--fixed-strings", "--line-number", "--no-filename", "--color=never", "--case-sensitive")
GIT_ARGS = ("--no-pager", "--no-optional-locks", "--literal-pathspecs", "-c", "core.fsmonitor=false")
VERSION = re.compile(r"(?<!\d)v?(\d+)\.(\d+)(?:\.(\d+))?")


def executable(command: str, project: Path | None = None) -> Path | None:
    name = f"{command}.exe" if os.name == "nt" else command
    entries = os.get_exec_path()
    if command == "rg" and os.name == "nt":
        entries = [str(app_directory() / "cli"), *entries]
    for entry in entries:
        folder = Path(entry.strip('"'))
        if not folder.is_absolute():
            continue
        path = (folder / name).resolve()
        if path.is_file() and (project is None or not path.is_relative_to(project)):
            return path
    return None


def run(command: list, *, data: bytes | None = None, cwd: Path | None = None,
        env: dict | None = None, timeout: float = TIMEOUT) -> tuple[int, bytes]:
    """Run a fixed adapter with both time and captured-output limits."""
    with TemporaryFile() as source:
        if data is not None:
            source.write(data)
            source.seek(0)
        with subprocess.Popen(command, cwd=cwd, env=env, stdin=source, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            expired = Event()

            def terminate():
                expired.set()
                process.kill()

            timer = Timer(timeout, terminate)
            timer.start()
            try:
                output = process.stdout.read(OUTPUT_LIMIT + 1)
                if len(output) > OUTPUT_LIMIT:
                    process.kill()
                    reject(ErrorCode.RESOURCE_BUDGET_EXCEEDED, "La sortie de la commande dépasse la limite.")
                code = process.wait()
                if expired.is_set():
                    reject(ErrorCode.RESOURCE_BUDGET_EXCEEDED, "Le délai de la commande est dépassé.")
                return code, output
            finally:
                timer.cancel()


def discover(cli: CLI, project: Path | None = None, *, runtime: Path | None = None) -> tuple[Path | None, dict]:
    if cli.command == "python":
        path = runtime / "python.exe" if runtime is not None else None
    else:
        path = executable(cli.command, project)
    info = {"command": cli.command, "operations": cli.operations, "fallback": cli.fallback,
            "platforms": ("windows",) if cli.sandbox else ("windows", "linux", "macos"),
            "effects": "sandbox-only" if cli.sandbox else "read-only",
            "minimum_version": ".".join(map(str, cli.minimum)), "status": "missing"}
    if path is None or not path.is_file():
        return None, info
    try:
        code, output = run([path, "--version"])
        match = VERSION.search(output.decode("utf-8", errors="replace"))
    except (OSError, ProjectError):
        code, match = -1, None
    version = tuple(int(number or 0) for number in match.groups()) if match else ()
    info["version"] = ".".join(map(str, version)) if version else None
    info["status"] = "available" if code == 0 and version >= cli.minimum else "incompatible"
    return (path if info["status"] == "available" else None), info


def status(project: Path, runtime: Path | None = None) -> list[dict]:
    return [discover(cli, project, runtime=runtime)[1] for cli in CLI_REGISTRY]


def search_project(project: Path, query: str, *, limit: int = 80, use_rg: bool = True) -> dict:
    if not query or len(query) > CODE_COLUMN_LIMIT or query.splitlines() != [query] or "\0" in query:
        reject(ErrorCode.CONTRACT_PRECONDITION_FAILED, "Indiquez un motif littéral sur une seule ligne.")
    if not 1 <= limit <= CODE_LINE_LIMIT:
        reject(ErrorCode.CONTRACT_PRECONDITION_FAILED, "Limite de recherche invalide.")
    project = project.resolve(strict=True)
    rg = discover(RG, project)[0] if use_rg else None
    until = monotonic() + TIMEOUT
    rows = []
    names = iter(sorted(project_sources(project, None), key=lambda name: (name.casefold(), name)))
    while batch := tuple(islice(names, 16)):
        remaining = until - monotonic()
        if remaining <= 0:
            reject(ErrorCode.RESOURCE_BUDGET_EXCEEDED, "Le délai de recherche est dépassé.")
        lines = list(search_lines(project, batch))
        selected = None
        if rg is not None:
            selected = rg_matches(rg, lines, query, limit - len(rows) + 1, timeout=remaining)
        candidates = (lines[index] for index in selected) if selected is not None else iter(lines)
        for name, index, line in candidates:
            position = line.find(query)
            if position < 0:
                continue
            if len(rows) >= limit:
                return {"lines": rows, "more": True}
            first = max(0, position - CODE_COLUMN_LIMIT // 4)
            excerpt = line[first:first + CODE_COLUMN_LIMIT]
            rows.append({"file": name, "line": index, "text": excerpt,
                         "excerpt": first > 0 or len(excerpt) < len(line)})
    return {"lines": rows, "more": False}


def search_lines(project: Path, names: tuple[str, ...]):
    for name in names:
        try:
            content = project_input(project_file(project, name), byte_limit=CODE_FILE_LIMIT).decode("utf-8-sig")
        except (OSError, UnicodeError, ProjectError):
            continue
        if "\0" not in content:
            yield from ((name, index, line) for index, line in enumerate(content.splitlines(), start=1))


def rg_matches(rg: Path, lines: list[tuple], query: str, maximum: int, *, timeout: float) -> list[int] | None:
    # Pass only admitted bytes, never a filename that rg could resolve itself.
    data = "".join(line + "\n" for _, _, line in lines).encode("utf-8")
    command = [rg, *RG_ARGS, f"--max-count={maximum}", f"--regexp={query}", "--", "-"]
    try:
        code, output = run(command, data=data, timeout=timeout)
        if code not in (0, 1):
            return None
        selected = [int(row.split(b":", 1)[0]) - 1 for row in output.split(b"\n") if row]
    except (OSError, ValueError, ProjectError):
        return None
    return selected if all(0 <= index < len(lines) for index in selected) else None


def inspect_git(project: Path, operation: str, file: str | None = None) -> str:
    project = project.resolve(strict=True)
    git_directory = project / ".git"
    if not ordinary_directory(git_directory):
        reject(ErrorCode.PERMISSION_DENIED, "Sélectionnez la racine d’un dépôt Git local autonome.")
    git, info = discover(GIT, project)
    if git is None:
        reject(ErrorCode.CONTRACT_PRECONDITION_FAILED, "Git est absent ou incompatible.", provider=info)
    if operation == "status" and file is None:
        args = ("status", "--porcelain=v1", "--ignore-submodules=all")
    elif operation == "diff":
        if file is not None:
            project_input(project_file(project, file), byte_limit=CODE_FILE_LIMIT)
        selected = ("--stat",) if file is None else ("--", file)
        args = ("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color",
                "--ignore-submodules=all", *selected)
    else:
        reject(ErrorCode.CONTRACT_PRECONDITION_FAILED, "Opération Git inconnue.")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CEILING_DIRECTORIES=str(project.parent), GIT_TERMINAL_PROMPT="0",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1")
    config = [git, *GIT_ARGS, "config", "--local", "--no-includes", "--null", "--name-only", "--list"]
    configured, keys = run(config, cwd=project, env=env)
    blocked = ("include.", "includeif.", "filter.", "core.worktree", "extensions.worktreeconfig")
    if configured or any(key.startswith(blocked) for key in keys.decode("utf-8", errors="replace").casefold().split("\0")):
        reject(ErrorCode.PERMISSION_DENIED, "La configuration Git locale impose un traitement non pris en charge.")
    code, output = run([git, *GIT_ARGS, *args], cwd=project, env=env)
    if code:
        reject(ErrorCode.ENVIRONMENT_OBSERVATION_FAILED, "Git n’a pas terminé l’inspection.", exit_code=code)
    if PRIVATE_KEY.search(output):
        reject(ErrorCode.PERMISSION_DENIED, "La sortie Git contient des données exclues.")
    return output.decode("utf-8", errors="replace")
