"""Commandes explicites de la conversation pour les outils de fichiers."""

from dataclasses import dataclass
import re

QUOTED = r'`[^`]*`|"[^"]*"|«[^»]*»'
PATH = rf"(?:{QUOTED}|[^\s?]+)"

FILE_TOOLS = {
    "read": (
        rf"(?:lis|lire)\s+(?P<file>{PATH})\s+(?:de la )?ligne\s+(?P<first>[0-9]{{1,9}})"
        r"(?:\s+(?:à|a)\s+(?:la ligne\s+)?(?P<last>[0-9]{1,9}))?",
        "Lis config.txt de la ligne 10 à 25",
    ),
    "find": (
        rf"(?:cherche|recherche|trouve)\s+(?P<search>{QUOTED})\s+dans\s+(?P<file>{PATH})",
        'Cherche "ancienne_url" dans config.txt',
    ),
    "replace": (
        rf"(?:(?:cherche|recherche|trouve)\s+(?P<find>{QUOTED})\s+dans\s+(?P<combined>{PATH})\s+"
        rf"et\s+remplace-la\s+par\s+(?P<with>{QUOTED})|"
        rf"(?:propose\s+de\s+)?remplacer?\s+(?P<search>{QUOTED})\s+par\s+(?P<text>{QUOTED})"
        rf"\s+dans\s+(?P<file>{PATH}))(?P<all>\s+(?:\(toutes les occurrences\)|toutes les occurrences))?",
        'Propose de remplacer "ancienne_url" par "nouvelle_url" dans config.txt',
    ),
    "create": (
        rf"(?:crée|cree|créer|creer)\s+(?:le fichier\s+)?(?P<file>{PATH})\s+avec\s+(?P<text>{QUOTED})",
        'Crée config.txt avec "mode=local"',
    ),
}

PROJECT_SEARCH = re.compile(rf'(?:cherche|recherche)\s+({QUOTED})\s+dans\s+(?:(?:le|ce)\s+)?projet', re.I)
PROJECT_GIT = re.compile(rf"git\s+(status|diff)(?:\s+({PATH}))?", re.I)


@dataclass(frozen=True)
class FileCommand:
    operation: str
    file: str
    search: str | None = None
    text: str | None = None
    first_line: int = 1
    limit: int = 80
    all_occurrences: bool = False


def unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and (text[0], text[-1]) in (("«", "»"), ('"', '"'), ("`", "`")):
        return text[1:-1]
    return text


def parse_file_command(request: str) -> FileCommand | None:
    for operation, (pattern, _) in FILE_TOOLS.items():
        match = re.fullmatch(pattern, request.strip().rstrip("?").rstrip(), re.IGNORECASE)
        if match is None:
            continue
        fields = match.groupdict()
        search = fields.get("search") or fields.get("find")
        text = fields.get("text") or fields.get("with")
        first = int(fields["first"]) if fields.get("first") else 1
        limit = int(fields["last"]) - first + 1 if fields.get("last") else 80
        return FileCommand(operation, unquote(fields.get("file") or fields["combined"]),
                           unquote(search) if search is not None else None,
                           unquote(text) if text is not None else None, first, limit, bool(fields.get("all")))
    return None
