"""Shell de saisie conversationnelle, suggestions et barre d’état async."""

from time import monotonic
import tkinter as tk
from tkinter import ttk


class ConversationComposer:
    """Mixin : champ multi-lignes, suggestions, progression et entrée vocale."""

    def entry_get(self):
        if isinstance(self.entry, tk.Text):
            return self.entry.get("1.0", "end-1c").strip()
        value = self.entry.get()
        return value.strip() if isinstance(value, str) else value

    def entry_clear(self):
        if isinstance(self.entry, tk.Text):
            self.entry.delete("1.0", "end")
        else:
            self.entry.delete(0, "end")

    def entry_append(self, text):
        self.entry.insert("end", text)

    def entry_set(self, text):
        self.entry_clear()
        if not text:
            return
        self.entry.insert("1.0" if isinstance(self.entry, tk.Text) else 0, text)

    def jump_message(self, direction):
        if not self.message_marks:
            return "break"
        current = self.transcript.index("insert")
        positions = [self.transcript.index(mark) for mark in self.message_marks]
        if direction < 0:
            candidates = [pos for pos in positions if self.transcript.compare(pos, "<", current)]
            target = candidates[-1] if candidates else positions[0]
        else:
            candidates = [pos for pos in positions if self.transcript.compare(pos, ">", current)]
            target = candidates[0] if candidates else positions[-1]
        self.transcript.configure(state="normal")
        self.transcript.mark_set("insert", target)
        self.transcript.see(target)
        self.transcript.configure(state="disabled")
        self.transcript.focus_set()
        return "break"

    def show_suggestions(self):
        for child in self.suggestions.winfo_children():
            child.destroy()
        ttk.Label(self.suggestions, text="Essayez", style="DataHint.TLabel").pack(side="left", padx=(0, 10))
        suggestions = (
            ("Vérifier le projet", "Vérifie ce projet"),
            ("Voir l’aide", None),
            ("Banc Notes", "Lance le banc Notes"),
        )
        for label, prompt in suggestions:
            if prompt is None:
                command = lambda: (self.hide_suggestions(), self.show_capabilities(True))
            else:
                command = lambda text=prompt: self.apply_suggestion(text)
            ttk.Button(self.suggestions, text=label, style="Quiet.TButton", command=command).pack(
                side="left", padx=(0, 8))
        self.suggestions.pack(fill="x", pady=(10, 0), before=self.controls)

    def apply_suggestion(self, text):
        self.hide_suggestions()
        self.entry_set(text)
        self.send()

    def hide_suggestions(self):
        self.suggestions.pack_forget()

    def toggle_voice_panel(self):
        if self.voice_visible.get():
            self.voice_panel.pack(fill="x", pady=(8, 0))
        else:
            self.voice_panel.pack_forget()

    def active_background_job(self):
        if self.intent_job is not None:
            return "Analyse en cours", self.intent_job[3]
        if self.check_job is not None:
            return "Vérification en cours", self.check_job[1]
        if self.project_job is not None:
            return "Préparation en cours", self.project_job
        if self.inventory_job is not None:
            return self.inventory_job[0], self.inventory_job[2]
        return None

    def refresh_job_status(self):
        active = self.active_background_job()
        if active is None:
            self.job_started = None
            self.job_status.pack_forget()
            return
        label, _job = active
        if self.job_started is None:
            self.job_started = monotonic()
        elapsed = max(0, int(monotonic() - self.job_started))
        self.job_status_label.configure(text=f"{label} · {elapsed} s")
        can_cancel = self.intent_job is not None or self.check_job is not None or self.project_job is not None
        self.job_cancel.configure(state="normal" if can_cancel else "disabled")
        if not self.job_status.winfo_ismapped():
            self.job_status.pack(fill="x", pady=(10, 0), before=self.controls)

    def cancel_active_job(self):
        if self.intent_job is not None:
            job = self.intent_job[3]
        elif self.check_job is not None:
            job = self.check_job[1]
        elif self.project_job is not None:
            job = self.project_job
        else:
            return
        if job.done():
            return
        if job.cancel():
            self.add("Akasha", "Opération annulée avant son démarrage.")
        elif self.intent_job is not None:
            self.intent_cancel.set()
            self.add("Akasha", "Arrêt demandé. En attente de la réponse du traitement.")
        else:
            self.add("Akasha", "Cette opération a déjà démarré et ne peut plus être annulée. Son résultat apparaîtra ici.")

    def show_open_diff(self):
        if self.proposal is not None and not self.open_diff.winfo_ismapped():
            self.open_diff.pack(side="right", padx=(0, 8), before=self.send_button)

    def open_full_diff(self):
        if self.proposal is not None:
            self.review_prepared(self.proposal.project, self.proposal.proposal)
