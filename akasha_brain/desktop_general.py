"""Entrées conversationnelles des compétences généralistes du bureau."""

from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
import tkinter as tk
from tkinter import ttk

from . import action_draft, folder_organization, general_csv, general_documents
from .conversation_memory import ConversationMemory
from .conversation_planning import web_targets
from .file_tools import QUOTED, unquote
from .memory_store import MemoryRefusal
from .planning import PlanningError
from .project_check import inspect_project
from .project_common import ProjectError
from .web_comparison import ComparisonReview

QUESTION = re.compile(r"(?:question sur (?:ce|le) dossier|cherche dans (?:ce|le) dossier)\s*:\s*(.+)", re.I)
SUMMARY = re.compile(rf"r[ée]sume (?:le document )?({QUOTED})", re.I)
DOCUMENT_COMPARE = re.compile(rf"compare (?:les (?:deux )?documents )?({QUOTED}) et ({QUOTED})", re.I)
SOURCE = re.compile(rf"ouvre (?:la )?source ({QUOTED}) (ligne|page) (\d{{1,6}})", re.I)
MOVE = re.compile(rf"propose (?:le déplacement|le renommage) de ({QUOTED}) vers ({QUOTED})", re.I)
CSV = re.compile(
    rf"(?P<verb>compare|analyse) (?:les? |des? )?csv (?P<first>{QUOTED})"
    rf"(?: et (?P<second>{QUOTED}))?(?: par (?:cl[ée] )?(?P<key>{QUOTED}|[\w-]+))?"
    rf"(?: total (?P<amount>{QUOTED}|[\w-]+)(?: par (?P<group>{QUOTED}|[\w-]+))?)?"
    rf"(?: s[ée]parateur (?P<separator>virgule|point-virgule|tabulation|barre verticale))?", re.I,
)
SEPARATORS = {"virgule": ",", "point-virgule": ";", "tabulation": "\t", "barre verticale": "|"}
PLAN = re.compile(rf"(?:fais un )?plan d['’]action (?:depuis|à partir de) ({QUOTED})", re.I)
WEB = re.compile(r"(?:compare|vérifie) (?:ces|les) (?:pages|sources)(?: web)?(?=\s|:|$)", re.I)
HABIT = "vérifications habituelles"
DEMO = Path(__file__).resolve().parents[1] / "examples" / "dossier-local"
DEMO_QUESTION = "Quand se renouvelle l’abonnement ?"


@dataclass(frozen=True)
class AppliedMove:
    proposal: folder_organization.Move
    reverse: folder_organization.Move
    undo: bool


def source_text(project, filename, unit, number):
    document = general_documents.read_document(project, filename)
    lines = [row.display() for row in document.passages if row.unit == unit and row.number == number]
    return general_documents.with_limitations(lines or ["Aucun texte extrait à cet emplacement."], document.limitations)


class GeneralSkills:
    def route_general(self, request):
        phrase = request.casefold().rstrip("?. ")
        if WEB.match(request):
            self.offer_web_comparison(request)
            return True
        if phrase == "coller des notes":
            self.draft_window("Notes à transformer", "", pasted=True)
            return True
        if phrase == "relance les vérifications habituelles de ce projet":
            self.replay_project_habit()
            return True
        if phrase == "lance la démo du dossier local":
            self.select_project(DEMO)
            self.general_job("Réponse sourcée", general_documents.local_question, DEMO_QUESTION)
            return True
        if match := QUESTION.fullmatch(request):
            self.general_job("Réponse sourcée", general_documents.local_question, match[1])
        elif match := SUMMARY.fullmatch(request):
            self.general_job("Résumé du document", general_documents.summarize, unquote(match[1]))
        elif (match := DOCUMENT_COMPARE.fullmatch(request)) and all(
                Path(unquote(name)).suffix.casefold() in general_documents.FORMATS for name in match.groups()):
            self.general_job("Comparaison de documents", general_documents.compare, *map(unquote, match.groups()))
        elif match := SOURCE.fullmatch(request):
            self.general_job("Source locale", source_text, unquote(match[1]), match[2].casefold(), int(match[3]))
        elif match := CSV.fullmatch(request):
            self.route_csv(match)
        elif phrase in {"organise ce dossier", "repère les doublons"}:
            self.general_job("Aperçu de classement", folder_organization.inspect)
        elif match := MOVE.fullmatch(request):
            self.general_job("Déplacement proposé", folder_organization.prepare, *map(unquote, match.groups()))
        elif phrase == "annule le dernier classement":
            move = next((move for project, move in reversed(self.move_history) if project == self.project), None)
            if move:
                self.offer_move(self.project, move, undo=True)
            else:
                self.add("Akasha", "Aucun déplacement à annuler dans ce dossier pour cette conversation.")
        elif match := PLAN.fullmatch(request):
            name = unquote(match[1])
            if Path(name).suffix.casefold() in {".wav", ".flac"}:
                self.request_intent(request)
            else:
                self.general_job("Plan d’action", lambda project, path: action_draft.from_document(
                    general_documents.read_document(project, path)), name)
        else:
            return False
        return True

    def general_job(self, label, work, *args, **kwargs):
        if self.inventory_job is not None:
            self.add("Akasha", "Une inspection locale est déjà en cours.")
        elif self.project is not None or self.choose_project():
            project = self.project
            self.inventory_job = (label, project, self.tasks.scheduler.submit(lambda: work(project, *args, **kwargs)))

    def route_csv(self, match):
        arguments = {key: unquote(value) for key, value in match.groupdict().items() if value is not None}
        verb = arguments.pop("verb").casefold()
        names = tuple(arguments.pop(key) for key in ("first", "second") if key in arguments)
        if len(names) != (2 if verb == "compare" else 1):
            self.add("Akasha", "Indiquez un CSV à analyser ou deux CSV à comparer.")
            return
        delimiter = SEPARATORS.get(arguments.pop("separator", "").casefold())
        self.general_job("Analyse CSV", general_csv.analyze, names, delimiter=delimiter, **arguments)

    def offer_web_comparison(self, request):
        if self.intent_job is not None:
            self.add("Akasha", "Une demande est déjà en cours. Son résultat apparaîtra ici.")
            return
        urls = web_targets(request, ())
        focus = re.match(r"\s+sur\s+(.+?)\s*:\s*https://", WEB.sub("", request, count=1), re.I)
        question = focus[1] if focus else ""
        try:
            self.pending_web = ComparisonReview.prepare(urls, question)
        except (PlanningError, ValueError) as error:
            self.add("Akasha", error.error.message if isinstance(error, PlanningError) else str(error))
            return
        addresses = "\n".join(review.target.url for review in self.pending_web.reviews)
        self.add("Accord requis", f"Autorisez une lecture HTTPS de chaque adresse indiquée.\n{addresses}\n"
                 "Cet accord est utilisable une seule fois et expire après cinq minutes.")
        self.offer("Autoriser ces lectures", "read_web")

    def offer_move(self, project, move, *, undo=False):
        self.pending_move = (project, move, undo)
        self.add("Déplacement à approuver", move.display())
        self.offer("Confirmer le retour arrière" if undo else "Appliquer ce déplacement", "apply_folder_move")

    def start_move(self):
        pending, self.pending_move = self.pending_move, None
        if pending is None or pending[0] != self.project:
            self.add("Akasha", "Préparez un nouveau déplacement pour le dossier actif.")
            return
        project, move, undo = pending
        if self.inventory_job is not None:
            self.offer_move(project, move, undo=undo)
            self.add("Akasha", "Attendez la fin de l’inspection en cours.")
            return

        def apply(selected):
            return AppliedMove(move, folder_organization.apply(selected, move, approved=True), undo)

        self.general_job("Classement du dossier", apply)

    def show_general_result(self, project, result):
        if isinstance(result, AppliedMove):
            if result.undo:
                self.move_history.remove((project, result.proposal))
            else:
                self.move_history.append((project, result.reverse))
            message = f"{project.name} · {result.proposal.display()}"
            if not result.undo:
                message += "\n« Annule le dernier classement » permet de revenir en arrière."
            self.add("Déplacement appliqué", message)
        elif project == self.project and isinstance(result, action_draft.Draft):
            self.show_draft(result)
        elif project == self.project and isinstance(result, folder_organization.Move):
            self.offer_move(project, result)
        else:
            return False
        return True

    def draft_preferences(self):
        style, context = "liste", ()
        if self.session_store is not None:
            memory = ConversationMemory.from_sessions(self.session_store)
            session = self.session_record.id
            try:
                format_value, source = action_draft.preference(memory, self.session_store, session, self.project,
                                                               action_draft.FORMAT)
                decision, source_decision = action_draft.preference(memory, self.session_store, session, self.project,
                                                                    action_draft.DECISION)
            except (MemoryRefusal, ProjectError, OSError, sqlite3.Error):
                context = ("Préférences mémorisées indisponibles.",)
            else:
                if format_value and format_value.casefold() in action_draft.FORMATS:
                    style = format_value.casefold()
                elif format_value:
                    source += ("Format mémorisé non reconnu. Formats disponibles : liste, tableau.",)
                context = source + source_decision
                if decision:
                    context += (f"Décision mémorisée : « {decision} »",)
        return style, context

    def show_draft(self, draft):
        style, context = self.draft_preferences()
        self.draft_window("Brouillon du plan d’action", draft.display(style=style, context=context))

    def draft_window(self, title, content, *, pasted=False):
        window = tk.Toplevel(self.parent)
        window.title(title)
        window.geometry("760x480")
        window.configure(bg="#111723")
        frame = ttk.Frame(window, padding=12, style="Data.TFrame")
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        theme = ttk.Style(window)
        colors = {"bg": theme.lookup("Data.Treeview", "background") or "#192232",
                  "fg": theme.lookup("Data.TLabel", "foreground") or "#ECF1F8"}
        editor = tk.Text(frame, wrap="word", undo=True, insertbackground=colors["fg"], **colors)
        editor.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, command=editor.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        editor.configure(yscrollcommand=scroll.set)
        editor.insert("1.0", content)
        editor.focus_set()

        def submit():
            try:
                draft = action_draft.from_pasted(editor.get("1.0", "end-1c"))
            except ValueError as error:
                status.configure(text=str(error))
                return
            window.destroy()
            self.show_draft(draft)

        def copy():
            window.clipboard_clear()
            window.clipboard_append(editor.get("1.0", "end-1c"))
            status.configure(text="Brouillon copié.")

        status = ttk.Label(frame, style="DataMuted.TLabel")
        status.grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Button(frame, text="Créer le brouillon" if pasted else "Copier le brouillon",
                   command=submit if pasted else copy).grid(row=2, column=0, sticky="e", pady=(8, 0))

    def replay_project_habit(self):
        if self.session_store is None or (self.project is None and not self.choose_project()):
            self.add("Akasha", "Sélectionnez un dossier dans une session équipée de la mémoire locale.")
            return
        memory = ConversationMemory.from_sessions(self.session_store)
        try:
            records = memory.recall(self.session_store, self.session_record.id, HABIT, project=self.project)
        except (MemoryRefusal, ProjectError, OSError, sqlite3.Error) as error:
            self.add("Akasha", f"Vérifications habituelles indisponibles. {error}")
            return
        routine = next((fact["value"].casefold() for fact in records if fact["key"] == HABIT), "")
        if routine not in {"inspection statique", "tests en bac"}:
            self.add("Akasha", "Aucune routine prise en charge. Exemple « Retiens projet vérifications habituelles = tests en bac ».")
            return

        def check(project):
            inspection = inspect_project(project)
            return inspection.summary() if routine == "inspection statique" else inspection

        self.general_job("Vérifications habituelles", check)
