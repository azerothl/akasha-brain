"""Aperçu de classement et déplacement individuel réversible sur Windows."""

from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath

from .project import project_file, project_input, project_lease
from .project_check import ordinary_directory, project_sources
from .project_common import ProjectError, digest, identity, project_scope
from .project_transition import deletion_revision

MAX_FILE = 8 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
CATEGORIES = {
    **dict.fromkeys((".txt", ".md", ".markdown", ".pdf", ".docx", ".odt"), "documents"),
    **dict.fromkeys((".csv", ".xlsx", ".ods"), "tableaux"),
    **dict.fromkeys((".png", ".jpg", ".jpeg", ".gif", ".webp"), "images"),
    **dict.fromkeys((".wav", ".mp3", ".flac", ".m4a"), "audio"),
}


@dataclass(frozen=True)
class Move:
    scope: str
    source: str
    destination: str
    fingerprint: str
    revision: dict
    source_parent: dict
    destination_parent: dict

    def display(self) -> str:
        return f"{self.source} → {self.destination}"


def inspect(project: Path) -> str:
    groups, suggestions, excluded = {}, [], 0
    total = 0
    names = sorted(project_sources(project, None), key=str.casefold)
    for name in names:
        try:
            path = project_file(project, name)
            size = path.stat().st_size
            if size > MAX_FILE or total + size > MAX_TOTAL:
                excluded += 1
                continue
            content = project_input(path, byte_limit=min(MAX_FILE, MAX_TOTAL - total))
        except (OSError, ProjectError):
            excluded += 1
            continue
        total += len(content)
        groups.setdefault(digest(content), []).append(name)
        if "/" in name or (category := CATEGORIES.get(path.suffix.casefold())) is None:
            continue
        if not ordinary_directory(project / category):
            continue
        destination = f"{category}/{name}"
        try:
            project_file(project, destination, absent=True)
        except (OSError, ProjectError):
            continue
        suggestions.append(f'Propose le déplacement de "{name}" vers "{destination}"')
    duplicates = [names for names in groups.values() if len(names) > 1]
    lines = [f"Doublons exacts · {len(duplicates)} groupes"]
    lines.extend("  • " + " / ".join(group[:8]) + (f" (+{len(group) - 8})" if len(group) > 8 else "")
                 for group in duplicates[:20])
    if len(duplicates) > 20:
        lines.append(f"{len(duplicates) - 20} autres groupes.")
    lines += ["", f"Déplacements proposés vers les dossiers existants · {len(suggestions)}", *suggestions[:20]]
    if excluded:
        lines.append(f"{excluded} fichiers hors limites ou inaccessibles.")
    return "\n".join(lines)


def prepare(project: Path, source: str, destination: str) -> Move:
    if source.casefold() == destination.casefold():
        raise ValueError("Indiquez deux chemins différents.")
    if any(part.startswith(".") and part != ".."
           for name in (source, destination) for part in PurePosixPath(name).parts):
        raise ValueError("Les fichiers et dossiers masqués sont exclus du classement.")
    original = project_file(project, source)
    target = project_file(project, destination, absent=True)
    revision = deletion_revision(original.lstat())
    fingerprint = digest(project_input(original, byte_limit=MAX_FILE))
    if revision != deletion_revision(original.lstat()):
        raise ValueError("Le fichier a changé pendant la préparation. Relancez l’aperçu.")
    return Move(project_scope(project), source, destination, fingerprint, revision,
                identity(original.parent), identity(target.parent))


def apply(project: Path, move: Move, *, approved: bool) -> Move:
    if not approved:
        raise ValueError("Un accord est requis pour ce déplacement.")
    if os.name != "nt":
        raise ValueError("Le déplacement avec protection contre l’écrasement est réservé à Windows.")
    project = project.resolve(strict=True)
    with project_lease(identity(project)):
        if prepare(project, move.source, move.destination) != move:
            raise ValueError("Le dossier ou le fichier a changé. Préparez un nouvel aperçu.")
        source = project_file(project, move.source)
        target = project_file(project, move.destination, absent=True)
        # Windows rename échoue si une destination concurrente apparaît.
        source.rename(target)
        return Move(move.scope, move.destination, move.source, move.fingerprint, move.revision,
                    move.destination_parent, move.source_parent)
