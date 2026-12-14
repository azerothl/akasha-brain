"""Offres d’accord conversationnelles et réponses textuelles."""

from __future__ import annotations

ACCEPT = frozenset({
    "autoriser", "autorise", "oui", "ok", "accepter", "accepte", "daccord", "d accord", "d'accord",
})
REFUSE = frozenset({"refuser", "refuse", "non"})
CANCEL = frozenset({"annule", "annuler"})


def parse_consent_reply(request: str) -> str | None:
    """Return ``accept``, ``refuse``, ``cancel``, or ``None`` for free text."""
    # Never discard a question, a negation in another script or a qualifying emoji.
    phrase = request.strip().casefold().replace("’", "'")
    if phrase.endswith((".", "!")):
        phrase = phrase[:-1].rstrip()
    if phrase in CANCEL:
        return "cancel"
    if phrase in REFUSE:
        return "refuse"
    if phrase in ACCEPT:
        return "accept"
    return None


class ConversationConsent:
    """Mixin : offre persistante, refus et annulation textuelle."""

    def consent_pending(self):
        return self.action is not None or self.audio_decision is not None

    def dismiss_offer(self):
        self.action = None
        self.confirm.pack_forget()
        self.refuse.pack_forget()

    def offer(self, title, action):
        self.action = action
        self.confirm.configure(text=title, style="Launch.TButton")
        self.confirm.pack(side="left")
        self.refuse.pack(side="left", padx=(8, 0))

    def answer_audio(self, decision):
        pending, self.audio_decision = self.audio_decision, None
        if pending is not None:
            self.dismiss_offer()
            pending.set_result(decision)

    def refuse_action(self):
        if self.audio_decision is not None:
            self.answer_audio("decline")
            self.add("Akasha", "Téléchargement refusé.")
            return
        action = self.action
        self.dismiss_offer()
        if action == "read_web":
            self.pending_web = None
        elif action == "download_image_artifact":
            self.pending_image = None
        elif action == "prepare_gap_proposal":
            self.pending_gap = None
        elif action == "apply_folder_move":
            self.pending_move = None
        self.add("Akasha", "Accord refusé.")

    def cancel_consent(self):
        if self.audio_decision is not None:
            self.answer_audio("cancel")
            self.add("Akasha", "Demande d’accord annulée.")
            return
        action = self.action
        self.dismiss_offer()
        if action == "read_web":
            self.pending_web = None
        elif action == "download_image_artifact":
            self.pending_image = None
        elif action == "prepare_gap_proposal":
            self.pending_gap = None
        elif action == "apply_folder_move":
            self.pending_move = None
        self.add("Akasha", "Demande d’accord annulée.")
