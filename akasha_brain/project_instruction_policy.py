"""Evidence-based diagnostics for recognized project test conventions."""

from dataclasses import dataclass
import re

TOOLS = {"node --test", "vitest", "jest", "pytest", "unittest"}
TOOL = re.compile(r"^(?:(?:python3?|py)\s+-m\s+|(?:npx|npm\s+exec)\s+)?"
                  r"(node\s+--test|vitest|jest|pytest|unittest)(?=\s|$)")
SNIPPET = re.compile(r"`([^`]+)`")
JS_TEST_IMPORT = re.compile(r"""^\s*import\s+.*?\sfrom\s+['"](node:test|vitest|@jest/globals)['"]""")
PY_TEST_IMPORT = re.compile(r"^\s*(?:from|import)\s+(pytest|unittest)(?:\s|$)")
IMPORTS = {"node:test": "node --test", "@jest/globals": "jest", "vitest": "vitest",
           "pytest": "pytest", "unittest": "unittest"}


@dataclass(frozen=True)
class Evidence:
    command: str
    source: str


def command(text):
    if any(separator in text for separator in "|;&><"):
        return None
    match = TOOL.match(text.strip())
    return " ".join(match[1].split()) if match else None


def documented(path, text):
    return [Evidence(tool, f"{path}:{line_number}")
            for line_number, line in enumerate(text.splitlines(), start=1)
            for item in SNIPPET.findall(line)
            if (tool := command(item))]


def observe_test_import(path, text):
    matcher = PY_TEST_IMPORT if path.endswith(".py") else JS_TEST_IMPORT
    for line_number, line in enumerate(text.splitlines(), start=1):
        if match := matcher.match(line):
            yield Evidence(IMPORTS[match.group(1)], f"{path}:{line_number}")


def resolve_test_convention(instructions, observed, *, documentation=(), accepted_migration=None,
                            remembered=(), incomplete=False):
    """The migration is provided by the caller after explicit operator acceptance."""
    instructions = tuple(dict.fromkeys(instructions))
    documentation = tuple(dict.fromkeys(documentation))
    observed = tuple(dict.fromkeys(observed))
    docs = instructions + documentation
    if accepted_migration is not None and accepted_migration.command not in TOOLS:
        raise ValueError("Unsupported migration convention.")
    choices = {evidence.command for evidence in observed}
    current = next(iter(choices)) if len(choices) == 1 and not incomplete else None
    target = accepted_migration.command if accepted_migration else current
    conflicts = tuple(evidence for evidence in docs if evidence.command != target) if target else ()
    has_disagreement = len(choices | {evidence.command for evidence in docs}) > 1
    if not (has_disagreement or accepted_migration or remembered or (incomplete and (docs or observed))):
        return []
    lines = ["\nConvention de test"]
    if incomplete:
        lines.append("Échantillon incomplet : examen limité à 32 fichiers de test lisibles.")
    for title, evidence in (
        ("Consignes", instructions), ("Documentation", documentation),
        ("Code, tests et configuration", observed),
        ("Migration acceptée", (accepted_migration,) if accepted_migration else ()),
    ):
        lines.extend(f"- {title} · {item.command} [{item.source}]" for item in evidence)
    if accepted_migration:
        reason = "cible de migration explicitement acceptée"
    elif current:
        reason = "convention corroborée par les fichiers observés"
    else:
        reason = None
    if reason:
        lines.append(f"Choix proposé · {target} ({reason}).")
    elif has_disagreement or incomplete:
        lines.append("Les éléments observés ne suffisent pas à départager les conventions.")
    if conflicts:
        lines.append("Consignes en divergence · " + ", ".join(sorted({item.source for item in conflicts})) + ".")
    if remembered:
        lines.extend(f"- Mémoire à vérifier · {item.command} [{item.source}]" for item in remembered)
        lines.append("La provenance des faits mémorisés est conservée pour vérification.")
    return lines
