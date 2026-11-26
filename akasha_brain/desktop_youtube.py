"""Accords et rapports YouTube Analytics dans une conversation Windows."""

from concurrent.futures import Future, TimeoutError
from datetime import date, datetime
from pathlib import Path
from queue import Empty, SimpleQueue
import re
import sqlite3
from threading import Event, Thread
from time import monotonic
from tkinter import filedialog, simpledialog, ttk
from urllib.parse import parse_qs, urlsplit

from .conversation_planning import references
from .conversation_vault import SessionVault
from .desktop_jobs import DesktopJobs
from .memory_store import MemoryRefusal
from .service_registry import ServiceError
from .vault_windows import KeyStoreUnavailable
from .web_collection import URL_PATTERN
from .youtube_analytics import YouTubeAnalytics


SUBJECT = re.compile(r"\b(?:youtube|ma cha[îi]ne)\b", re.IGNORECASE)
METRICS = re.compile(r"\b(?:vues|visionnage|statistiques|analytics|rapport)\b", re.IGNORECASE)
ASK = re.compile(r"^(?:donne|affiche|montre|consulte|lis|quel|combien|rapport|statistiques|vues)", re.IGNORECASE)
REVOKE = re.compile(r"^(?:révoque|révoquer|déconnecte|déconnecter)\b", re.IGNORECASE)
DAY_COUNT = re.compile(r"\b(\d+)\s*(?:derniers\s+)?jours?\b", re.IGNORECASE)
OTHER_WINDOW = re.compile(r"\b(?:hier|aujourd’hui|aujourd'hui|cette semaine|ce mois|mois dernier|"
                          r"\d+\s+(?:derniers?\s+|dernières?\s+)?(?:heures?|semaines?|mois|ans?))\b", re.IGNORECASE)
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
CHANNEL = re.compile(r"\bUC[A-Za-z0-9_-]{22}(?![A-Za-z0-9_-])")
ERRORS = {
    "connection_unavailable": "Cette session n’a pas de chaîne autorisée. Utilisez « Connecter YouTube… ».",
    "connection_revoked": "L’accès YouTube de cette session a été révoqué. Lecture refusée.",
    "youtube_channel_choice": "Plusieurs chaînes sont liées à cette session. Précisez l’identifiant UC de la chaîne.",
    "youtube_channel_invalid": "Indiquez l’identifiant UC de la chaîne YouTube.",
    "youtube_already_connected": "Cette chaîne est déjà autorisée dans cette session.",
    "egress_approval_required": "Accord refusé. La demande YouTube est arrêtée.",
    "approval_expired": "L’accord YouTube a expiré. Reformulez la demande.",
    "report_dates_invalid": "Indiquez une date de fin passée au format AAAA-MM-JJ, pour une période de 28 jours.",
    "oauth_desktop_client_required": "Sélectionnez le JSON d’un client OAuth Google de type Application de bureau.",
    "oauth_callback_timeout": "Google n’a pas renvoyé l’autorisation dans le délai du navigateur.",
    "oauth_browser_unavailable": "Le navigateur Google n’a pas pu s’ouvrir.",
    "oauth_consent_denied": "L’autorisation a été refusée dans Google.",
    "oauth_reconnect_required": "L’autorisation Google a expiré ou a été retirée. Reconnectez la chaîne.",
    "youtube_channel_or_api_denied": "Google refuse l’accès. Vérifiez le compte, la chaîne et l’activation de YouTube Analytics API.",
    "credential_unavailable": "Le jeton de cette session est indisponible. Reconnectez la chaîne pour lire ses chiffres.",
    "google_revocation_unconfirmed": "La lecture est bloquée localement. Google n’a pas confirmé la révocation. Réessayez.",
}


def present_report(report):
    result, source = report["result"], report["provenance"]
    observed = datetime.fromisoformat(source["observed_at"]).astimezone().strftime("%d/%m/%Y à %H:%M")
    lines = [f"Chaîne {source['channel']}",
             f"Période demandée du {result['requested_start']} au {result['requested_end']} inclus."]
    if result["days_returned"]:
        partial = "Période partielle · " if result["coverage"] == "partial" else ""
        hours, minutes = divmod(result["watch_minutes"], 60)
        views = f"{result['views']:,}".replace(",", "\u202f")
        lines += [f"{partial}{result['days_returned']}/28 jours renvoyés, du {result['first_returned_day']} "
                  f"au {result['last_returned_day']}.",
                  f"{views} vues · {hours} h {minutes:02d} min de visionnage estimé sur les jours reçus."]
    else:
        lines.append("Aucun jour disponible. YouTube n’a fourni aucun total pour cette période.")
    lines += [f"Source YouTube Analytics · Relevé le {observed}.", source["destination"]]
    return "\n".join(lines)


class YouTubeConversation:
    def __init__(self, pane, project_bar, page):
        self.pane = pane
        self.job = self.operation = self.decision = self.cancelled = None
        self.updates = SimpleQueue()
        self.connect_button = ttk.Button(project_bar, text="Connecter YouTube…", command=self.choose_client)
        self.connect_button.pack(side="right")
        self.bar = ttk.Frame(page, style="Data.TFrame")
        self.allow = ttk.Button(self.bar, command=lambda: self.answer(True))
        self.allow.pack(side="left")
        self.refuse = ttk.Button(self.bar, text="Refuser", command=lambda: self.answer(False))
        self.refuse.pack(side="left", padx=6)
        pane.parent.bind("<Unmap>", self.hidden, add="+")
        pane.parent.bind("<Destroy>", self.hidden, add="+")

    def hidden(self, event):
        if event.widget is self.pane.parent:
            self.cancel()

    def choose_client(self):
        if self.busy():
            return
        channel = simpledialog.askstring("Connecter YouTube", "Identifiant UC de la chaîne",
                                         parent=self.pane.parent)
        if not channel:
            return
        path = filedialog.askopenfilename(parent=self.pane.parent, title="Client OAuth Google de bureau",
                                          filetypes=(("Fichier JSON", "*.json"),))
        if path:
            self.connect(channel.strip(), Path(path))

    def connect(self, channel, client):
        def operation(analytics, session, approve):
            if any(row["channel"] == channel and row["state"] == "connected"
                   for row in analytics.connections(session)):
                raise ServiceError("youtube_already_connected")
            return analytics.connect_account(session, channel, client, approve)

        self.start("connect", operation)

    def route(self, request):
        if not SUBJECT.search(request) or URL_PATTERN.search(request) or references(request):
            return False
        if REVOKE.match(request):
            action, end = "revoke", None
        elif ASK.match(request) and METRICS.search(request):
            counts, dates = DAY_COUNT.findall(request), DATE.findall(request)
            try:
                if any(count != "28" for count in counts) or len(dates) > 1 or OTHER_WINDOW.search(request):
                    raise ValueError
                end = date.fromisoformat(dates[0]) if dates else None
            except ValueError:
                self.pane.add("YouTube Analytics", ERRORS["report_dates_invalid"])
                return True
            action = "report"
        else:
            return False
        channels = set(CHANNEL.findall(request))
        if len(channels) > 1:
            self.pane.add("YouTube Analytics", "Indiquez une seule chaîne dans la demande.")
            return True
        channel = next(iter(channels), None)

        def operation(analytics, session, approve):
            grant = YouTubeConversation.select_connection(analytics, session, channel, action)
            if action == "revoke":
                return analytics.revoke(session, grant, approve)
            return analytics.report(session, grant, end, approve)

        self.start(action, operation)
        return True

    @staticmethod
    def select_connection(analytics, session, channel, action):
        rows = [row for row in analytics.connections(session) if channel is None or row["channel"] == channel]
        states = {"connected", "revocation_pending", "credential_unavailable"} if action == "revoke" else {"connected"}
        candidates = [row for row in rows if row["state"] in states]
        if len({row["channel"] for row in candidates}) > 1:
            raise ServiceError("youtube_channel_choice")
        if candidates:
            return candidates[0]["connection"]
        if rows and all(row["state"] in ("revoked", "revocation_pending") for row in rows):
            if action == "revoke" and rows[0]["state"] == "revoked":
                return rows[0]["connection"]
            raise ServiceError("connection_revoked")
        raise ServiceError("credential_unavailable" if rows else "connection_unavailable")

    def busy(self):
        if self.job is None:
            return False
        self.pane.add("YouTube Analytics", "Une demande YouTube est déjà en cours dans cette session.")
        return True

    def start(self, action, operation):
        if self.busy():
            return
        session = self.pane.session_record.id
        directory, store = self.pane.tasks.directory, self.pane.session_store
        updates = self.updates
        self.operation = action
        self.job = job = Future()
        self.cancelled = cancelled = Event()
        self.pane.add("YouTube Analytics", {
            "report": "Je vérifie l’autorisation de cette session.",
            "connect": "Je prépare l’autorisation Google.",
            "revoke": "Je vérifie la connexion à révoquer.",
        }[action])

        def approve(preview):
            decision = Future()
            updates.put((preview, decision))
            until = monotonic() + 300
            while not cancelled.is_set() and monotonic() < until:
                try:
                    return decision.result(timeout=.1) is True and not cancelled.is_set()
                except TimeoutError:
                    continue
            return False

        def run():
            return operation(YouTubeAnalytics(SessionVault(directory, store)), session, approve)

        # Le consentement réseau ne prend pas une place dans la file Windows Sandbox.
        Thread(target=DesktopJobs.execute, args=((job, run),), name="Akasha YouTube Analytics").start()

    def answer(self, approved):
        decision, self.decision = self.decision, None
        if self.bar.winfo_exists():
            self.bar.pack_forget()
        if decision is not None:
            decision.set_result(approved)
            if approved and self.operation == "connect":
                self.pane.add("YouTube Analytics", "Autorisez la chaîne dans le navigateur Google.")

    def cancel(self):
        if self.cancelled is not None:
            self.cancelled.set()
        if self.decision is not None:
            self.answer(False)

    def show_review(self, preview):
        channel = preview["channel"]
        if self.operation == "report":
            query = parse_qs(urlsplit(preview["destination"]).query)
            message = (f"Autoriser la lecture YouTube Analytics pour la chaîne {channel}, "
                       f"du {query['startDate'][0]} au {query['endDate'][0]} inclus ?\n"
                       f"La lecture enverra une demande à {urlsplit(preview['destination']).hostname} "
                       f"et renouvellera le jeton auprès de {urlsplit(preview['token_endpoint']).hostname}.")
            label = "Autoriser la lecture YouTube"
        elif self.operation == "connect":
            message = (f"Ouvrir Google pour autoriser la chaîne {channel} en lecture seule ?\n"
                       "Akasha vérifiera l’accès à la chaîne après le consentement Google.")
            label = "Ouvrir Google"
        else:
            message = (f"Révoquer l’accès à la chaîne {channel} ?\n"
                       "Google retire les autorisations accordées à ce projet OAuth.")
            label = "Confirmer la révocation YouTube"
        self.pane.add("Accord requis", message)
        self.allow.configure(text=label)
        self.bar.pack(fill="x", pady=(6, 0))

    def poll(self):
        if self.job is None:
            return
        try:
            preview, decision = self.updates.get_nowait()
        except Empty:
            pass
        else:
            self.decision = decision
            if self.cancelled.is_set() or self.job.done():
                self.answer(False)
            else:
                self.show_review(preview)
        if not self.job.done():
            return
        job, self.job = self.job, None
        if self.decision is not None:
            self.answer(False)
        self.cancelled = None
        try:
            result = job.result()
        except ServiceError as error:
            self.pane.add("YouTube Analytics", ERRORS.get(error.code, "La demande YouTube n’a pas abouti."))
            return
        except (MemoryRefusal, KeyStoreUnavailable, sqlite3.Error, OSError, ValueError):
            self.pane.add("YouTube Analytics", "Le registre ou le coffre Windows de la session est indisponible.")
            return
        if self.operation == "report":
            self.pane.add("YouTube Analytics", present_report(result), narration_only=True)
        elif self.operation == "connect":
            self.pane.add("YouTube Analytics", f"Chaîne {result['channel']} autorisée dans cette session. "
                          "Demandez les vues et le temps de visionnage sur 28 jours.")
        else:
            self.pane.add("YouTube Analytics", "Google a confirmé la révocation. Le jeton a été retiré du coffre Windows.")
