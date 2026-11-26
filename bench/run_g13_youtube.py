"""Rejouer dans le bureau Windows la lecture YouTube et la révocation."""

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic, sleep
import tkinter as tk
from unittest.mock import patch

from akasha_brain import desktop_youtube, youtube_oauth
from akasha_brain.desktop import Desktop
from akasha_brain.desktop_tasks import NotesTasks
from akasha_brain.vault_windows import SecretMissing, WindowsKeyStore
from bench.run_g10_web import button, send


REQUEST = "Donne-moi les vues et le temps de visionnage de ma chaîne sur 28 jours"
REVOKE = "Révoque l’accès à ma chaîne YouTube"


def wait(root, ready, timeout=25):
    until = monotonic() + timeout
    while not ready():
        if monotonic() >= until:
            raise TimeoutError("Le bureau n’a pas atteint l’étape attendue.")
        root.update()
        sleep(.015)
    root.update()


def transcript(pane):
    return pane.transcript.get("1.0", "end")


def replay(root, directory, client, channel, complete_end, *, notify=lambda _: None):
    workspace = Desktop(root, NotesTasks(directory, None, None, False)).conversation
    root.update()
    pane = workspace.current
    assert pane.project is None and pane.entry.winfo_viewable()
    trail = []
    transport = youtube_oauth.https

    def observe(method, host, path, **kwargs):
        status, body = transport(method, host, path, **kwargs)
        trail.append((method, host, path, status, body if method == "GET" and status == 200 else None))
        return status, body

    def review(p, label):
        wait(root, lambda: p.youtube.decision is not None or p.youtube.job is None)
        assert p.youtube.bar.winfo_viewable(), transcript(p).rsplit("\n\n", 2)[-2]
        assert p.youtube.allow.cget("text") == label

    def done(p, timeout=25):
        wait(root, lambda: p.youtube.job is None, timeout=timeout)

    def report(p, request, coverage):
        offset = len(trail)
        send(p, request)
        review(p, "Autoriser la lecture YouTube")
        assert len(trail) == offset
        p.youtube.allow.invoke()
        done(p)
        outbound = trail[offset:]
        assert len(outbound) == 2 and outbound[0][2] == "/token" and outbound[1][0] == "GET"
        website = json.loads(outbound[1][4])
        columns = [column["name"] for column in website["columnHeaders"]]
        rows = [dict(zip(columns, row, strict=True)) for row in website.get("rows", [])]
        assert 0 < len(rows) <= 28
        observed = "complete" if len(rows) == 28 else "partial"
        assert observed == coverage, f"Couverture réelle {observed}, cas attendu {coverage}."
        views, minutes = (sum(row[key] for row in rows) for key in ("views", "estimatedMinutesWatched"))
        hours, remainder = divmod(minutes, 60)
        summary = transcript(p).rsplit("YouTube Analytics\n", 1)[1]
        assert "Source YouTube Analytics" in summary and "youtubeanalytics.googleapis.com" in summary
        assert f"{len(rows)}/28 jours renvoyés" in summary and f"{hours} h {remainder:02d} min" in summary
        assert f"{views:,}".replace(",", "\u202f") in summary
        assert ("Période partielle" in summary) == (coverage == "partial")
        assert min(row["day"] for row in rows) in summary and max(row["day"] for row in rows) in summary
        return {"days_returned": len(rows), "coverage": observed, "views": views, "watch_minutes": minutes,
                "first_returned_day": min(row["day"] for row in rows),
                "last_returned_day": max(row["day"] for row in rows)}

    with patch.object(youtube_oauth, "https", observe):
        with patch.object(desktop_youtube.simpledialog, "askstring", return_value=channel), patch.object(
                desktop_youtube.filedialog, "askopenfilename", return_value=str(client)):
            pane.youtube.connect_button.invoke()
        review(pane, "Ouvrir Google")
        assert not trail
        notify("Autorisez maintenant la chaîne dans le navigateur Google.")
        pane.youtube.allow.invoke()
        done(pane, timeout=210)
        assert "autorisée dans cette session" in transcript(pane), transcript(pane).rsplit("\n\n", 2)[-2]
        notify("Connexion Google vérifiée dans le bureau.")
        offset = len(trail)
        request = f"{REQUEST} jusqu’au {complete_end.isoformat()}"
        send(pane, request)
        review(pane, "Autoriser la lecture YouTube")
        pane.youtube.refuse.invoke()
        done(pane)
        assert len(trail) == offset and "Accord refusé" in transcript(pane)

        complete = report(pane, request, "complete")
        assert complete["last_returned_day"] == complete_end.isoformat()
        assert complete["first_returned_day"] == (complete_end - timedelta(days=27)).isoformat()
        notify("Rapport complet de 28 jours affiché après accord.")
        partial = report(pane, REQUEST, "partial")
        notify("Période partielle signalée dans la conversation.")

        offset = len(trail)
        button(workspace.selector.master, "Nouvelle session").invoke()
        other = workspace.current
        send(other, REQUEST)
        done(other)
        other_text = transcript(other)
        assert "Cette session n’a pas de chaîne autorisée" in other_text and channel not in other_text
        assert "Relevé le" not in other_text and not other.youtube.bar.winfo_viewable() and len(trail) == offset
        workspace.select(pane.session_record.id)
        assert workspace.current is pane
        handle, = pane.session_vault().handles(pane.session_record.id)

        send(pane, REVOKE)
        review(pane, "Confirmer la révocation YouTube")
        assert len(trail) == offset
        pane.youtube.allow.invoke()
        done(pane)
        assert len(trail) == offset + 1 and trail[-1][:4] == ("POST", youtube_oauth.TOKEN_HOST, "/revoke", 200)
        assert "Google a confirmé la révocation" in transcript(pane)
        assert pane.session_vault().handles(pane.session_record.id) == ()
        try:
            secret = WindowsKeyStore().get(handle)
        except SecretMissing:
            pass
        else:
            secret[:] = bytes(len(secret))
            raise AssertionError("Une entrée YouTube est encore présente dans le coffre Windows.")
        send(pane, REQUEST)
        done(pane)
        assert "Lecture refusée" in transcript(pane).rsplit("YouTube Analytics\n", 1)[1]
        assert not pane.youtube.bar.winfo_viewable() and len(trail) == offset + 1
        notify("Révocation confirmée, jeton effacé et lecture bloquée.")
        return {"status": "passed", "complete": complete, "partial": partial, "read_requires_consent": True,
                "refusal_prevents_network": True, "session_isolation": True,
                "google_revoked": True, "vault_entry_removed": True, "post_revocation_network_calls": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", type=Path, required=True)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--complete-end", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Les assertions du rejeu doivent être actives.")
    directory = Path(mkdtemp(prefix="akasha-g13-", dir=args.output.resolve().parent))
    print(f"Dossier de la session de test {directory}", flush=True)
    root = tk.Tk()
    try:
        report = replay(root, directory, args.client, args.channel, args.complete_end,
                        notify=lambda message: print(message, flush=True))
    finally:
        root.destroy()
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
