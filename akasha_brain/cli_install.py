"""Import approuvé d'un exécutable ripgrep portable dans le cache Akasha."""

import argparse
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from .desktop_settings import app_directory
from .project_cli import run

VERSION = "15.2.0"
TRIPLE = "x86_64-pc-windows-msvc"
ARCHIVE = f"ripgrep-{VERSION}-{TRIPLE}"
MAX_BYTES = 16 * 1024**2


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    member: str
    sha256: str


RELEASE = Release(VERSION, f"https://github.com/BurntSushi/ripgrep/releases/download/{VERSION}/{ARCHIVE}.zip",
                  f"{ARCHIVE}/rg.exe", "71b2fef860abe467217a538ff31de02f5258807c0129f771846f87bd029aafc5")


def plan(directory: Path, release: Release = RELEASE) -> dict:
    nominal = directory.parent.resolve() / directory.name
    if nominal.resolve() != nominal:
        raise ValueError("Le dossier d'installation ne doit pas être un lien.")
    details = {"tool": "rg", "version": release.version, "source": release.url,
               "archive_sha256": release.sha256, "destination": str(nominal / "rg.exe")}
    return {**details, "approval_sha256": sha256(json.dumps(details, sort_keys=True).encode()).hexdigest()}


def install(archive: Path, directory: Path, approved: str, *, release: Release = RELEASE) -> dict:
    request = plan(directory, release)
    if request["approval_sha256"] != approved:
        raise ValueError("Accord requis pour cette version et cette destination.")
    if os.name != "nt" or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise ValueError("Cette distribution portable est réservée à Windows x64.")
    with archive.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or sha256(data).hexdigest() != release.sha256:
        raise ValueError("L'archive ne correspond pas à la distribution approuvée.")
    with ZipFile(BytesIO(data)) as bundle:
        matches = [member for member in bundle.infolist() if member.filename == release.member]
        if len(matches) != 1 or matches[0].is_dir() or matches[0].file_size > MAX_BYTES:
            raise ValueError("Exécutable portable absent ou invalide.")
        program = bundle.read(matches[0])
    destination = Path(request["destination"])
    directory = destination.parent
    directory.mkdir(parents=True, exist_ok=True)
    if directory.resolve() != directory or destination.resolve() != destination:
        raise ValueError("La destination a changé.")
    if destination.exists():
        with destination.open("rb") as stream:
            if stream.read(MAX_BYTES + 1) == program:
                return {**request, "status": "already_installed"}
        raise ValueError("Une autre version existe à la destination. Elle est préservée.")
    with TemporaryDirectory(prefix=".ripgrep-", dir=directory) as stage:
        candidate = Path(stage) / "rg.exe"
        candidate.write_bytes(program)
        code, result = run([candidate, "--version"])
        if code != 0 or result.split()[:2] != [b"ripgrep", release.version.encode()]:
            raise ValueError("La version de l'exécutable n'a pas été vérifiée.")
        candidate.rename(destination)
    return {**request, "status": "installed"}


def main() -> int:
    from .project_common import ProjectError

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("plan")
    apply = commands.add_parser("apply")
    apply.add_argument("archive", type=Path)
    apply.add_argument("--approve", required=True)
    args = parser.parse_args()
    directory = app_directory() / "cli"
    try:
        result = plan(directory) if args.command == "plan" else install(args.archive, directory, args.approve)
    except (OSError, ValueError, BadZipFile, ProjectError) as error:
        print(json.dumps({"status": "refused", "message": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
