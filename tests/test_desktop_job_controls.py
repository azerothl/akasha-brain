from concurrent.futures import Future
from queue import SimpleQueue
from threading import Event
from unittest.mock import Mock

import pytest

from akasha_brain.desktop_conversation import ConversationPane
from akasha_brain.desktop_sessions import ConversationWorkspace
from akasha_brain.desktop_voice import VoiceComposer, VoiceRequest
from bench.run_g10_web import send


def pane_with_job(kind, job, project):
    pane = ConversationPane.__new__(ConversationPane)
    pane.parent = Mock()
    pane.add = Mock()
    pane.project = project
    pane.intent_cancel = Event()
    pane.replies = SimpleQueue()
    pane.intent_progress = SimpleQueue()
    pane.inventory_job = pane.audio_decision = pane.proposal = None
    pane.intent_job = ("test", project, 0, job) if kind == "intent" else None
    pane.check_job = (project, job) if kind == "check" else None
    pane.project_job = job if kind == "project" else None
    pane.open_diff = Mock()
    pane.job_status = Mock()
    pane.job_status_label = Mock()
    pane.job_cancel = Mock()
    pane.job_started = None
    return pane


@pytest.mark.parametrize("kind", ["intent", "check", "project"])
def test_cancel_queued_job_keeps_polling_and_processes_next_result(kind, tmp_path):
    job = Future()
    pane = pane_with_job(kind, job, tmp_path)
    pane.cancel_active_job()
    assert job.cancelled()
    pane.poll()
    assert pane.active_background_job() is None
    pane.parent.after.assert_called_once_with(150, pane.poll)
    assert pane.proposal is None
    next_job = Future()
    next_job.set_result({"test": "next", "wall_s": 0.1, "message": "ok"})
    pane.check_job = (tmp_path, next_job)
    pane.poll()
    assert "next" in pane.check_result


@pytest.mark.parametrize("kind", ["intent", "check", "project"])
def test_running_job_is_not_reported_as_stopped_or_forgotten(kind, tmp_path):
    job = Future()
    job.set_running_or_notify_cancel()
    pane = pane_with_job(kind, job, tmp_path)
    pane.cancel_active_job()
    assert pane.active_background_job()[1] is job
    assert not job.cancelled()
    assert pane.intent_cancel.is_set() == (kind == "intent")
    expected = "Arrêt demandé" if kind == "intent" else "ne peut plus être annulée"
    assert expected in pane.add.call_args.args[1]
    job.set_exception(RuntimeError("worker finished"))
    pane.poll()
    assert "worker finished" in pane.add.call_args.args[1]
    pane.parent.after.assert_called_once_with(150, pane.poll)


def test_switch_session_restores_controls_even_if_the_voice_panel_is_hidden():
    workspace = ConversationWorkspace.__new__(ConversationWorkspace)
    workspace.selector = Mock()
    workspace.notify = Mock()
    current = workspace.current = Mock()
    voice = current.voice = VoiceComposer.__new__(VoiceComposer)
    voice.request = VoiceRequest(None)
    voice.job = Future()
    voice.job.set_running_or_notify_cancel()
    voice.timer = voice.mic = None
    voice.record, voice.import_button, voice.cancel_button, voice.status = Mock(), Mock(), Mock(), Mock()
    request, job = voice.request, voice.job
    record = Mock(id="second", title="Autre session")
    workspace.sessions = {"second": Mock()}
    workspace.render_session(record)
    assert request.cancelled.is_set()
    assert voice.request is voice.job is None
    voice.record.configure.assert_called_once_with(text="Dicter au micro", state="normal")
    voice.import_button.state.assert_called_once_with(["!disabled"])
    voice.cancel_button.pack_forget.assert_called_once_with()
    job.set_result({"text": "Brouillon périmé"})
    current.entry_append.assert_not_called()


def test_help_cannot_replace_a_pending_approval():
    pane = ConversationPane.__new__(ConversationPane)
    pane.project = pane.session_store = pane.communication = pane.audio_decision = None
    pane.action = "read_web"
    pane.add, pane.offer = Mock(), Mock()
    pane.show_capabilities(True)
    pane.add.assert_called_once()
    pane.offer.assert_not_called()


def test_project_change_from_tools_invalidates_the_pending_replacement(tmp_path):
    pane = ConversationPane.__new__(ConversationPane)
    pane.project = tmp_path / "first"
    pane.reader, pane.voice = Mock(), Mock()
    pane.confirm, pane.refuse = Mock(), Mock()
    pane.update_project_label = Mock()
    pane.session_store = pane.intent_job = pane.audio_decision = None
    pane.action = "prepare_replacement"
    pane.change, pane.test_file = object(), "check.py"
    pane.select_project(tmp_path / "second")
    assert pane.change is pane.test_file is pane.action is None
    pane.confirm.pack_forget.assert_called_once()


def test_web_replay_uses_the_nested_send_button():
    pane = Mock()
    pane.entry.master.winfo_children.return_value = []
    send(pane, "Question")
    pane.entry_set.assert_called_once_with("Question")
    pane.send_button.invoke.assert_called_once_with()


def test_new_session_does_not_inherit_windows_or_late_proposals(tmp_path, monkeypatch):
    from akasha_brain import desktop

    host = desktop.Desktop.__new__(desktop.Desktop)
    first, second = Mock(project=tmp_path), Mock(project=None)
    host.conversation = Mock(current=first)
    host.root, host.tasks = Mock(), Mock(directory=tmp_path)
    host.data_registry = tmp_path / "data.sqlite"
    host.windows = desktop.SessionWindows(tmp_path / "proposal", ("initial",))
    host.session_windows = {first: host.windows}
    original = host.windows

    for name in ("DataWindow", "ReviewWindow", "ProjectWindow"):
        monkeypatch.setattr(desktop, name, Mock(side_effect=lambda *args, **kwargs: Mock(project=args[1])))
    host.open_data()
    host.open_review()
    host.open_project()
    complete = desktop.ProjectWindow.call_args.args[5]
    select = desktop.ProjectWindow.call_args.kwargs["on_project"]
    host.switch_session_windows(second)
    host.conversation.current = second
    original.data.window.withdraw.assert_called_once()
    original.review.close.assert_called_once()
    original.project.close.assert_called_once()
    assert host.selected_project() is None
    host.open_data()
    host.open_review()
    host.open_project()
    assert desktop.DataWindow.call_args.args[2] is None
    assert desktop.ReviewWindow.call_args.args[1:] == (None, None)
    assert desktop.ProjectWindow.call_args.args[1] is None
    assert desktop.ProjectWindow.call_args.args[6] == ()

    select(tmp_path)
    host.conversation.sync_project.assert_called_once_with(tmp_path, owner=first)
    complete(tmp_path, tmp_path / "late")
    assert original.review.proposal == tmp_path / "late"
    original.review.show.assert_called_once()
    assert host.windows.proposal is None
    host.windows.review.load.assert_not_called()
    host.switch_session_windows(first)
    host.conversation.current = first
    assert host.windows is original and host.selected_project() == tmp_path
