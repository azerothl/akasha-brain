"""Lecture locale bornée avec références aux passages effectivement lus."""

from dataclasses import dataclass
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
import re
import unicodedata

from .project import project_file, project_input
from .project_check import project_sources
from .project_common import ProjectError

FORMATS = {".txt", ".md", ".markdown", ".pdf"}
MAX_BYTES = 8 * 1024 * 1024
MAX_LINES = 1500
MAX_LINE_LENGTH = 1000
STOP = set("a au aux avec c ce ces cela cet cette d dans de des du elle en est et eux il je l la le les leur lui "
           "m moi ne nos notre nous on ou par pas pour qu quand quel quelle quelles quels qui s sa se ses son sur "
           "t ta te tes ton tu un une vos votre vous y".split())
MONTHS = "janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre"
DATED_STATEMENT = re.compile(rf"^(.+?)\b(\d{{1,2}}\s+(?:{MONTHS})|\d{{4}}-\d{{2}}-\d{{2}})\b", re.I)


@dataclass(frozen=True)
class Passage:
    file: str
    number: int
    text: str
    unit: str = "ligne"

    def display(self) -> str:
        return f"[{self.file} · {self.unit} {self.number}] {self.text}"


@dataclass(frozen=True)
class Document:
    passages: tuple[Passage, ...]
    limitations: tuple[str, ...] = ()


def normalized(text: str) -> str:
    return " ".join(text.split())


def terms(text: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", text.casefold())
    words = re.findall(r"[^\W_]+", "".join(char for char in plain if not unicodedata.combining(char)))
    return {word for word in words if len(word) > 1} - STOP


def pdf_pages(data: bytes):
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ModuleNotFoundError as error:
        raise ValueError("Lecture PDF indisponible. Installez la dépendance locale pypdf indiquée dans le README.") from error
    try:
        pdf = PdfReader(BytesIO(data))
        if pdf.is_encrypted:
            raise ValueError("Le PDF est chiffré.")
        if len(pdf.pages) > 80:
            raise ValueError("Le PDF dépasse le plafond de 80 pages.")
        for number, page in enumerate(pdf.pages, start=1):
            yield number, page.extract_text() or ""
    except PdfReadError as error:
        raise ValueError("Le PDF ne peut pas être lu.") from error


def read_document(project: Path, name: str) -> Document:
    path = project_file(project, name)
    if path.suffix.casefold() not in FORMATS:
        raise ValueError("Formats pris en charge : texte UTF-8, Markdown et PDF textuel.")
    data = project_input(path, byte_limit=MAX_BYTES)
    if path.suffix.casefold() == ".pdf":
        sections = pdf_pages(data)
        unit = "page"
    else:
        decoded = data.decode("utf-8-sig")
        if "\0" in decoded:
            raise ValueError("Ce fichier ne contient pas de texte UTF-8 exploitable.")
        sections = ((number, line) for number, line in enumerate(decoded.splitlines(), start=1))
        unit = "ligne"

    passages, limitations, missing = [], [], []
    for number, contents in sections:
        if unit == "page" and not contents.strip():
            missing.append(number)
        for line in contents.splitlines():
            if not line.strip():
                continue
            if len(passages) >= MAX_LINES:
                limitations.append(f"{name} · lecture limitée à {MAX_LINES} passages.")
                break
            if len(line) > MAX_LINE_LENGTH and not any("extraits longs" in item for item in limitations):
                limitations.append(f"{name} · extraits longs tronqués.")
            passages.append(Passage(name, number, line.strip()[:MAX_LINE_LENGTH], unit))
        else:
            continue
        break
    if missing:
        limitations.append(f"{name} · pages sans texte extractible (OCR nécessaire) : {', '.join(map(str, missing))}.")
    return Document(tuple(passages), tuple(limitations))


def with_limitations(lines, limitations) -> str:
    if limitations:
        lines += ["", "Limites de la lecture", *limitations]
    return "\n".join(lines)


def local_question(project: Path, question: str) -> str:
    search = terms(question)
    if not search:
        raise ValueError("Précisez le sujet de la question.")
    ranked, limitations = [], []
    names = sorted(project_sources(project, FORMATS), key=str.casefold)
    if len(names) > 32:
        limitations.append("Seuls les 32 premiers documents ont été examinés. Choisissez un dossier plus précis.")
    for name in names[:32]:
        try:
            document = read_document(project, name)
        except (ProjectError, OSError, ValueError) as error:
            limitations.append(f"{name} · lecture impossible. {error}")
            continue
        limitations.extend(document.limitations)
        for passage in document.passages:
            shared = len(search & terms(passage.text))
            if shared >= min(2, len(search)):
                ranked.append((shared, passage))
    if not ranked:
        return with_limitations(["Je n’ai trouvé aucun passage qui permette de répondre à cette question."], limitations)
    best = max(score for score, _ in ranked)
    relevant = [passage for score, passage in ranked if score == best]
    by_file, dates = {}, {}
    for passage in relevant:
        by_file.setdefault(passage.file, passage)
        if match := DATED_STATEMENT.match(passage.text):
            dates.setdefault(normalized(match[1]).casefold(), {}).setdefault(match[2].casefold(), passage)
    conflict = next((list(group.values())[:2] for group in dates.values() if len(group) > 1), [])
    selected = list(dict.fromkeys([*conflict, *by_file.values()]))[:6]
    lines = ["Passages les plus pertinents", *(passage.display() for passage in selected)]
    others = len(by_file.keys() - {passage.file for passage in selected})
    if others:
        lines.append(f"{others} autres documents contiennent des passages de pertinence comparable.")
    values = {normalized(passage.text).casefold() for passage in selected}
    if conflict:
        lines.append("Les passages indiquent des dates différentes pour le même énoncé.")
    elif len(values) > 1:
        lines.append("Les sources donnent des formulations différentes. Vérifiez les passages avant de trancher.")
    return with_limitations(lines, limitations)


def summarize(project: Path, name: str) -> str:
    document = read_document(project, name)
    highlights = [passage.display() for passage in document.passages if not passage.text.startswith("#")][:6]
    return with_limitations(["Résumé extractif", *(highlights or ["Aucun passage exploitable."])], document.limitations)


def compare(project: Path, before: str, after: str) -> str:
    left, right = read_document(project, before), read_document(project, after)
    original = [normalized(item.text) for item in left.passages]
    updated = [normalized(item.text) for item in right.passages]
    changes = [change for change in SequenceMatcher(None, original, updated, autojunk=False).get_opcodes()
               if change[0] != "equal"]
    lines = [f"{before} → {after}"]
    if not changes:
        lines.append("Aucun changement dans le texte extrait après normalisation des espaces."
                     if original else "Aucun texte comparable dans les deux documents.")
    labels = {"insert": "Ajout", "delete": "Retrait", "replace": "Révision"}
    for operation, first, last, start, end in changes[:20]:
        removed, added = left.passages[first:last], right.passages[start:end]
        typography = operation == "replace" and [typographic_form(row.text) for row in removed] == [
            typographic_form(row.text) for row in added]
        lines.append("Reformulation typographique" if typography else labels[operation])
        for prefix, rows in (("−", removed), ("+", added)):
            lines.extend(f"{prefix} {row.display()}" for row in rows[:8])
            if len(rows) > 8:
                lines.append(f"  {len(rows) - 8} autres passages dans ce bloc.")
    if len(changes) > 20:
        lines.append(f"{len(changes) - 20} autres blocs modifiés.")
    return with_limitations(lines, left.limitations + right.limitations)


def typographic_form(text: str) -> str:
    return normalized(text).translate(str.maketrans("’‘“”", "\x27\x27\x22\x22"))
