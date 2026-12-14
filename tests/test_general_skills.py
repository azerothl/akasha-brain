from concurrent.futures import Future
from datetime import datetime, timedelta, timezone
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from akasha_brain import action_draft, desktop_conversation, folder_organization, general_csv, general_documents
from akasha_brain import meeting_minutes, web_collection
from akasha_brain.conversation_memory import LIMIT, ConversationMemory
from akasha_brain.conversation_planning import explicit_media_step, references
from akasha_brain.conversation_sessions import SessionStore
from akasha_brain.desktop_conversation import ConversationPane
from akasha_brain.desktop_general import HABIT
from akasha_brain.memory_backup import backup, restore
from akasha_brain.project_common import ProjectError


def put(directory, name, text):
    (directory / name).write_text(text, encoding="utf-8")


def conversation(project):
    def submit(operation):
        future = Future()
        try:
            future.set_result(operation())
        except Exception as error:
            future.set_exception(error)
        return future

    pane = ConversationPane.__new__(ConversationPane)
    pane.entry = Mock()
    pane.confirm = Mock()
    pane.refuse = Mock()
    pane.suggestions = Mock()
    pane.hide_suggestions = Mock()
    pane.voice = None
    pane.add = Mock()
    pane.seal_request = Mock(return_value=False)
    pane.project = project
    pane.intent_job = pane.inventory_job = pane.pending_intent = pane.audio_decision = pane.last_summary_project = None
    pane.change = pane.session_store = pane.session_record = None
    pane.action = pane.pending_web = pane.pending_image = pane.pending_gap = pane.pending_move = None
    pane.move_history = []
    pane.tasks = SimpleNamespace(scheduler=SimpleNamespace(submit=submit))
    return pane


def send(pane, request):
    pane.entry.get.return_value = request
    pane.send()
    pane.poll_inventory()


def test_dossier_answer_sources_abstention_and_opening(tmp_path):
    put(tmp_path, "abonnement.md", "# Contrat\n\nL’abonnement se renouvelle le 15 mars.\n")
    put(tmp_path, "archive.txt", "L’abonnement se renouvelle le 20 mars.")
    pane = conversation(tmp_path)
    send(pane, "Question sur ce dossier : quand se renouvelle l’abonnement ?")
    answer = pane.add.call_args.args[1]
    assert "[abonnement.md · ligne 3]" in answer and "15 mars" in answer
    assert "[archive.txt · ligne 1]" in answer and "dates différentes" in answer
    send(pane, 'Ouvre source "abonnement.md" ligne 3')
    assert "15 mars" in pane.add.call_args.args[1]
    send(pane, "Question sur ce dossier : quelle est la masse de Saturne ?")
    assert "aucun passage" in pane.add.call_args.args[1]
    with pytest.raises(ProjectError, match="Chemin de projet interdit"):
        general_documents.read_document(tmp_path, "../externe.txt")


def test_dossier_does_not_hide_conflicting_passages_in_one_file(tmp_path):
    put(tmp_path, "abonnement.md", "L’abonnement se renouvelle le 15 mars.\nL’abonnement se renouvelle le 20 mars.")
    answer = general_documents.local_question(tmp_path, "Quand se renouvelle l’abonnement ?")
    assert "[abonnement.md · ligne 1]" in answer and "[abonnement.md · ligne 2]" in answer
    assert "dates différentes" in answer


def test_document_comparison_has_page_citations_and_shares_pdf_reading(tmp_path, monkeypatch):
    put(tmp_path, "avant.md", "L'abonnement se renouvelle le 15 mars.\nFrais de dossier : 4 euros.")
    put(tmp_path, "après.pdf", "%PDF synthetic")
    monkeypatch.setattr(general_documents, "pdf_pages", lambda data: iter([
        (1, "L’abonnement se renouvelle le 15 mars."),
        (2, ""),
        (3, "Frais de dossier : 8 euros.\nLe paiement par carte est possible."),
    ]))
    pane = conversation(tmp_path)
    send(pane, 'Compare les documents "avant.md" et "après.pdf"')
    result = pane.add.call_args.args[1]
    assert "Reformulation typographique" not in result  # Several adjacent lines were revised together.
    assert "Révision" in result and "[avant.md · ligne 2]" in result and "[après.pdf · page 3]" in result
    assert "OCR nécessaire) : 2" in result
    send(pane, 'Résume "après.pdf"')
    assert "[après.pdf · page 1]" in pane.add.call_args.args[1]
    assert (tmp_path / "après.pdf").read_text(encoding="utf-8") == "%PDF synthetic"


def test_text_pdf_is_read_without_modifying_sources(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = pypdf.PdfWriter()
    writer.add_blank_page(400, 400)
    page = writer.add_blank_page(400, 400)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
        })
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 14 Tf 40 300 Td (L'abonnement se renouvelle le 15 mars.) Tj ET")
    page.replace_contents(stream)
    pdf = tmp_path / "contrat.pdf"
    writer.write(pdf)
    original = pdf.read_bytes()
    put(tmp_path, "précédent.md", "L’abonnement se renouvelle le 12 mars.")
    pane = conversation(tmp_path)
    send(pane, "Question sur ce dossier : quand se renouvelle l’abonnement ?")
    report = pane.add.call_args.args[1]
    assert "[contrat.pdf · page 2]" in report and "15 mars" in report
    assert "OCR nécessaire) : 1" in report
    send(pane, 'Ouvre source "contrat.pdf" page 2')
    assert "[contrat.pdf · page 2]" in pane.add.call_args.args[1]
    send(pane, 'Compare les documents "précédent.md" et "contrat.pdf"')
    report = pane.add.call_args.args[1]
    assert "12 mars" in report and "15 mars" in report
    assert pdf.read_bytes() == original


def test_document_comparison_distinguishes_typographic_changes(tmp_path):
    put(tmp_path, "a.txt", "L'entrée est libre.\nLe billet coûte 5 euros.")
    put(tmp_path, "b.txt", "L’entrée est libre.\nLe billet coûte 5 euros.\nLe site ferme à 18 h.")
    report = general_documents.compare(tmp_path, "a.txt", "b.txt")
    assert "Reformulation typographique" in report and "Ajout" in report


def test_csv_route_preserves_origins_and_reports_duplicate_missing_and_exact_totals(tmp_path):
    old = "id;montant;catégorie\na;0,10;A\nb;0,20;B\nx;1,02;B\nx;2,1;B\n;4;A\n"
    put(tmp_path, "avant.csv", old)
    put(tmp_path, "après.csv", 'catégorie,montant,id\nA,"0,30",a\nB,"3,20",x\nA,"1 2",d\n')
    pane = conversation(tmp_path)
    send(pane, 'Compare les CSV "avant.csv" et "après.csv" par clé id total montant par catégorie')
    report = pane.add.call_args.args[1]
    assert "Total des 5 valeurs valides : 7.42" in report and "Total des 2 valeurs valides : 3.50" in report
    assert "Clés dupliquées (1)" in report and "Clés manquantes (1)" in report
    assert "Ajouts (1)" in report and "Suppressions (1)" in report and "Cellules modifiées (1)" in report
    assert "[avant.csv · ligne 2 · colonne montant]" in report and "Valeurs numériques invalides" in report
    assert (tmp_path / "avant.csv").read_text(encoding="utf-8") == old
    put(tmp_path, "irrégulier.csv", "id;valeur\na;1\nb\n")
    with pytest.raises(ValueError, match="ligne 3"):
        general_csv.analyze(tmp_path, ("irrégulier.csv",))


@pytest.mark.skipif(os.name != "nt", reason="Windows rename without overwrite")
def test_partial_folder_classification_undo_and_stale_paths(tmp_path):
    (tmp_path / "documents").mkdir()
    put(tmp_path, "a.txt", "un document")
    put(tmp_path, "copie.txt", "un document")
    pane = conversation(tmp_path)
    send(pane, "Organise ce dossier")
    preview = pane.add.call_args.args[1]
    assert "Doublons exacts · 1" in preview and "documents/a.txt" in preview
    assert not list((tmp_path / "documents").iterdir())
    send(pane, 'Propose le déplacement de "a.txt" vers "documents/a.txt"')
    assert pane.action == "apply_folder_move" and (tmp_path / "a.txt").is_file()
    pane.confirm_action()
    pane.poll_inventory()
    assert (tmp_path / "documents" / "a.txt").is_file() and (tmp_path / "copie.txt").is_file()
    send(pane, "Annule le dernier classement")
    pane.confirm_action()
    pane.poll_inventory()
    assert not pane.move_history and (tmp_path / "a.txt").is_file()

    move = folder_organization.prepare(tmp_path, "a.txt", "documents/a.txt")
    put(tmp_path, "a.txt", "version modifiée")
    with pytest.raises(ValueError, match="nouvel aperçu"):
        folder_organization.apply(tmp_path, move, approved=True)
    put(tmp_path / "documents", "a.txt", "collision")
    with pytest.raises(ProjectError, match="existe déjà"):
        folder_organization.prepare(tmp_path, "a.txt", "documents/a.txt")
    with pytest.raises(ProjectError, match="Chemin de projet interdit"):
        folder_organization.prepare(tmp_path, "a.txt", "../a.txt")


def test_web_comparison_confirms_then_reports_conflicts_and_partial_collection(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc).isoformat()

    def read(target):
        host = target.host
        if host == "absent.example":
            raise OSError("Unreachable")
        price = 15 if host == "un.example" else 20
        return web_collection.Observation(target.url, now, f"Tarif : {price} euros\nTarif annuel : 80 euros", False)

    collected = Mock(side_effect=read)
    monkeypatch.setattr(web_collection, "bounded_read", collected)
    monkeypatch.setattr(desktop_conversation, "app_directory", lambda: tmp_path)
    pane = conversation(tmp_path)
    send(pane, "Compare ces pages sur le tarif : https://un.example/a et https://deux.example/b et https://absent.example/c")
    assert pane.action == "read_web" and pane.pending_web.question == "le tarif"
    collected.assert_not_called()
    review = pane.pending_web
    pane.confirm_action()
    pane.poll_intent()
    report = pane.add.call_args.args[1]
    assert collected.call_count == 3 and "Concordances textuelles\ntarif annuel" in report
    assert "Divergences possibles\ntarif" in report and now in report
    assert "https://absent.example/c" in report and "Collecte indisponible" in report
    with pytest.raises(ValueError, match="déjà été utilisé"):
        review.collect(tmp_path / "audit.sqlite", approved=True, cancelled=lambda: False)


def test_action_draft_keeps_ambiguity_and_audio_timestamps():
    draft = action_draft.from_pasted("Notes\nMarie doit relire avant vendredi.\n- [ ] Confirmer le budget\n"
                                     "On doit contacter le prestataire, à confirmer.\n")
    assert draft.actions[0].owner == "Marie" and draft.actions[0].deadline == "vendredi"
    assert draft.actions[1].owner is None and "ligne 3" in draft.actions[1].source
    assert draft.actions[2].tentative and draft.actions[2].deadline is None
    request = 'Plan d’action depuis "réunion.wav"'
    assert explicit_media_step(request, references(request))["tool"] == "audio.meeting_minutes"
    meeting = meeting_minutes.analyze(
        {"segments": [{"start_ms": 2000, "end_ms": 4300, "text": "Paul doit vérifier avant le 4 mai.", "uncertain": False}],
         "engine": "synthetic", "execution": {}, "status": "ok", "duration_ms": 4300}, "réunion.wav")
    rendered = action_draft.from_meeting(meeting).display()
    assert "Paul" in rendered and "4 mai" in rendered and "[réunion.wav · 2.00–4.30 s]" in rendered


def test_action_draft_filters_completed_checkboxes_before_extraction():
    draft = action_draft.from_pasted("- [x] Marie doit envoyer le devis avant vendredi.\n"
                                     "1. [X] Paul doit classer le dossier.\n"
                                     "- [ ] Marie doit comparer les offres avant lundi.")
    action, = draft.actions
    assert action.text == "Marie doit comparer les offres avant lundi."
    assert action.owner == "Marie" and action.deadline == "lundi" and "ligne 3" in action.source


def test_durable_preferences_handle_scope_correction_and_erasure(tmp_path):
    clock = [datetime(2026, 12, 1, tzinfo=timezone.utc)]
    db = tmp_path / "sessions.sqlite"
    store = SessionStore(db, clock=lambda: clock[0])
    first = store.create()
    project = tmp_path / "project"
    project.mkdir()
    store.bind_project(first, project)
    memory = ConversationMemory.from_sessions(store)
    memory.record(store, first, action_draft.FORMAT, "tableau")
    memory.record(store, first, action_draft.FORMAT, "liste", project=project)
    memory.record(store, first, action_draft.DECISION, "Revue le lundi", project=project)
    store = SessionStore(db, clock=lambda: clock[0])
    second = store.create()
    store.bind_project(second, project)
    memory = ConversationMemory.from_sessions(store)
    assert action_draft.preference(memory, store, second, project, action_draft.FORMAT)[0] is None

    pane = conversation(project)
    pane.session_store = store
    pane.session_record = SimpleNamespace(id=second)
    pane.draft_window = Mock()
    draft = action_draft.from_pasted("Action : vérifier l’export.")
    pane.show_draft(draft)
    assert "diffère" in pane.draft_window.call_args.args[1]
    clock[0] += timedelta(seconds=1)
    memory.record(store, second, action_draft.FORMAT, "tableau", project=project, correction=True)
    pane.show_draft(draft)
    text = pane.draft_window.call_args.args[1]
    assert "| Action |" in text and "Revue le lundi" in text and "déclaration du 2026-12-01" in text
    memory.forget(store, second, action_draft.FORMAT, project=project)
    memory.forget(store, second, action_draft.FORMAT)
    pane.show_draft(draft)
    assert "| Action |" not in pane.draft_window.call_args.args[1]


def test_recent_mentions_do_not_hide_a_project_preference_conflict_or_routine(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    put(project, "check.py", "raise RuntimeError('Ne pas exécuter ce test')\n")
    store = SessionStore(tmp_path / "sessions.sqlite")
    first = store.create()
    store.bind_project(first, project)
    memory = ConversationMemory.from_sessions(store)
    memory.record(store, first, action_draft.FORMAT, "tableau")
    memory.record(store, first, action_draft.FORMAT, "liste", project=project)
    memory.record(store, first, HABIT, "tests en bac")
    memory.record(store, first, HABIT, "inspection statique", project=project)
    for i in range(LIMIT):
        memory.record(store, first, f"{HABIT} {i}", action_draft.FORMAT, project=project)

    pane = conversation(project)
    pane.session_store = SessionStore(store.path)
    second = pane.session_store.create()
    pane.session_store.bind_project(second, project)
    pane.session_record = pane.session_store.open(second)
    pane.draft_window = Mock()
    pane.show_draft(action_draft.from_pasted("Action : vérifier le devis."))
    draft = pane.draft_window.call_args.args[1]
    assert "diffère" in draft and "| Action |" not in draft

    send(pane, f"Rappelle projet {HABIT}")
    assert pane.add.call_args.args[1].startswith(f"{HABIT} · inspection statique")
    send(pane, "Relance les vérifications habituelles de ce projet")
    assert "Tests non exécutés" in pane.add.call_args.args[1]
    send(pane, f"Oublie projet {HABIT}")
    assert "Effacement vérifié" in pane.add.call_args.args[1]
    send(pane, "Relance les vérifications habituelles de ce projet")
    assert "Aucune routine" in pane.add.call_args.args[1]


def test_project_routine_replays_after_restart_and_keeps_test_consent(tmp_path):
    db = tmp_path / "sessions.sqlite"
    project = tmp_path / "project"
    project.mkdir()
    put(project, "check.py", "raise RuntimeError('Ce test exige un accord')\n")
    store = SessionStore(db)
    original = store.create()
    store.bind_project(original, project)
    memory = ConversationMemory.from_sessions(store)
    memory.record(store, original, HABIT, "tests en bac", project=project)
    stored = backup(memory)

    store = SessionStore(db)
    session = store.create()
    store.bind_project(session, project)
    memory = ConversationMemory.from_sessions(store)
    pane = conversation(project)
    pane.session_store, pane.session_record = store, store.open(session)
    pane.show_inspection = Mock()
    command = "Relance les vérifications habituelles de ce projet"
    send(pane, command)
    assert pane.show_inspection.call_args.args[0].test.label == "check.py"
    pane.show_inspection.reset_mock()
    memory.record(store, session, HABIT, "inspection statique", project=project, correction=True)
    send(pane, command)
    pane.show_inspection.assert_not_called()
    assert "Tests non exécutés" in pane.add.call_args.args[1]
    assert memory.forget(store, session, HABIT, project=project)["removed"] == 2
    assert restore(memory, stored["id"])["erased_omitted"] == 1
    send(pane, command)
    assert "Aucune routine" in pane.add.call_args.args[1]
