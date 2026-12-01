"""Extraire un plan d'action révisable, en gardant les sources et les incertitudes."""

from dataclasses import dataclass
import re

from .general_documents import Document, Passage
from .meeting_minutes import ACTION, ALTERNATIVE_OWNER, PRONOUN, TENTATIVE

FORMAT = "format de compte rendu"
DECISION = "décision de suivi"
FORMATS = {"liste", "tableau"}
AUDIO_REQUEST = re.compile(r"(?:fais un )?plan d['’]action (?:depuis|à partir de) @\s*[.!?]?", re.I)
BULLET = re.compile(r"^(?:[-*•]\s+|\d+[.)]\s+)")
CHECKBOX = re.compile(r"^\[([ xX])\]\s+")
TODO = re.compile(r"^todo\s*[:：]\s*\S", re.I)
DEADLINE = re.compile(
    r"\b(?:d’ici|d'ici|avant(?: le)?|pour le|au plus tard le|échéance\s*:)\s+"
    r"((?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)(?: prochain)?"
    r"|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?"
    r"|\d{1,2}\s+(?:janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)(?:\s+\d{4})?)\b",
    re.I,
)


@dataclass(frozen=True)
class Action:
    text: str
    source: str
    owner: str | None
    deadline: str | None
    tentative: bool = False


@dataclass(frozen=True)
class Draft:
    actions: tuple[Action, ...]
    limitations: tuple[str, ...] = ()

    def display(self, style: str = "liste", context: tuple[str, ...] = ()) -> str:
        lines = list(context)
        if self.actions and style == "tableau":
            lines += ["| Action | Responsable | Échéance | Source |", "| --- | --- | --- | --- |"]
        for action in self.actions[:60]:
            content = action.text + (" [action à valider]" if action.tentative else "")
            owner, deadline = action.owner or "à confirmer", action.deadline or "à confirmer"
            if style == "tableau":
                cells = (content, owner, deadline, action.source)
                lines.append("| " + " | ".join(cell.replace("|", r"\|") for cell in cells) + " |")
            else:
                lines.append(f"• {content}\n  Responsable : {owner} · Échéance : {deadline} · {action.source}")
        if len(self.actions) > 60:
            lines.append(f"{len(self.actions) - 60} autres actions repérées. Scindez la source pour les afficher.")
        if not self.actions:
            lines.append("Aucune action explicite détectée. Vous pouvez compléter le brouillon.")
        lines.extend(self.limitations)
        return "\n".join(lines)


def deadline(text: str) -> str | None:
    dates = {match[1].casefold() for match in DEADLINE.finditer(text)}
    return next(iter(dates)) if len(dates) == 1 else None


def from_document(document: Document) -> Draft:
    actions = []
    for passage in document.passages:
        line = BULLET.sub("", passage.text)
        checkbox = CHECKBOX.match(line)
        if checkbox:
            if checkbox[1].casefold() == "x":
                continue
            line = line[checkbox.end():]
        match = ACTION.match(line)
        if not (match or checkbox or TODO.match(line)):
            continue
        subject = (match["subject"] or "") if match else ""
        uncertain = line.endswith("?") or TENTATIVE.search(line) is not None
        named = (subject.istitle() and subject.casefold() not in PRONOUN and " " not in subject
                 and not ALTERNATIVE_OWNER.search(line) and not re.search(r"\b(?:ou|sinon)\b", line, re.I))
        source = f"[{passage.file} · {passage.unit} {passage.number}]"
        actions.append(Action(line, source, subject if named and not uncertain else None,
                              None if uncertain else deadline(line), uncertain))
    return Draft(tuple(actions), document.limitations)


def from_pasted(notes: str) -> Draft:
    if len(notes) > 24000:
        raise ValueError("Le bloc de notes est limité à 24 000 caractères.")
    if not notes.strip():
        raise ValueError("Collez les notes à analyser.")
    return from_document(Document(tuple(Passage("Notes collées", number, text.strip())
                                        for number, text in enumerate(notes.splitlines(), start=1) if text.strip())))


def from_meeting(report: dict) -> Draft:
    actions = []
    for point in report["actions"]:
        source = point["source"]
        citation = f"[{source['file']} · {source['start_ms'] / 1000:.2f}–{source['end_ms'] / 1000:.2f} s]"
        uncertain = point["transcript_uncertain"]
        actions.append(Action(point["text"], citation, point["attribution"]["mentioned_owner"],
                              None if uncertain else deadline(point["text"]), uncertain))
    return Draft(tuple(actions))


def preference(memory, sessions, session, project, name: str):
    matches = []
    for label, scope in (("personnelle", None), ("projet", project)):
        if scope is None and label == "projet":
            continue
        for fact in memory.recall(sessions, session, name, project=scope):
            if fact["key"] == name:
                matches.append((label, fact))
                break
    if len({fact["value"].casefold() for _, fact in matches}) > 1:
        return None, (f"« {name} » diffère entre la mémoire personnelle et le projet. Choisissez ou corrigez la portée.",)
    if not matches:
        return None, ()
    label, fact = matches[-1]
    return fact["value"], (f"Mémoire {label} · {name} · déclaration du {fact['recorded_at'][:10]}",)
