import gc
import os
from concurrent.futures import Future
from pathlib import WindowsPath
import stat
import subprocess
import tkinter as tk
from types import SimpleNamespace

import pytest

from akasha_brain.file_tools import parse_file_command
from akasha_brain.desktop_conversation import ConversationPane
from akasha_brain.project import inspect_code, prepare_text, preview_proposal
from akasha_brain.project_cli import executable, inspect_git, search_project
from akasha_brain.project_common import ProjectError


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Verrou de proposition Windows")


def test_text_proposal_search_diff_approval_and_conflict(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    file = project / "config.txt"
    file.write_bytes(b"\xef\xbb\xbfheader\r\nurl=ancien\r\nurl=ancien\r\n")
    command = parse_file_command('Cherche "ancien" dans config.txt et remplace-la par "nouveau"')
    rows = inspect_code(project, [command.file], contains=command.search, first_line=2, limit=1)
    assert rows["more"] and rows["lines"][0]["line"] == 2
    with pytest.raises(ProjectError, match="plusieurs fois"):
        prepare_text(project, tmp_path / "refused", command.file, command.text, search=command.search)
    out = tmp_path / "proposal"
    receipt = prepare_text(project, out, command.file, command.text, search=command.search, all_occurrences=True)
    assert receipt["occurrences"] == 2
    review = preview_proposal(project, out)
    assert "+url=nouveau" in review.diff and "-url=ancien" in review.diff
    with pytest.raises(ProjectError):
        review.apply(False)
    assert b"nouveau" not in file.read_bytes()
    review.apply(True)
    assert file.read_bytes() == b"\xef\xbb\xbfheader\r\nurl=nouveau\r\nurl=nouveau\r\n"
    assert review.apply(True)["replayed"]
    out = tmp_path / "stale"
    prepare_text(project, out, "config.txt", "ancien", search="nouveau", all_occurrences=True)
    file.write_bytes(b"mise a jour concurrente")
    with pytest.raises(ProjectError, match="a changé"):
        preview_proposal(project, out).apply(True)
    assert file.read_bytes() == b"mise a jour concurrente"


def test_create_rejects_existing_destination_outside_path_and_links(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    for name in ("../outside", ".git/config"):
        with pytest.raises(ProjectError):
            prepare_text(project, tmp_path / "denied", name, "x")
    out = tmp_path / "create"
    prepare_text(project, out, "empty.txt", "")
    file = project / "empty.txt"
    file.write_text("concurrent", encoding="utf-8")
    with pytest.raises(ProjectError, match="existe déjà"):
        preview_proposal(project, out).apply(True)
    assert file.read_text(encoding="utf-8") == "concurrent"
    file.unlink()
    preview_proposal(project, out).apply(True)
    assert file.read_bytes() == b""
    try:
        (project / "alias.txt").symlink_to(file)
    except OSError:
        return
    with pytest.raises(ProjectError):
        inspect_code(project, ["alias.txt"])


def test_project_search_excludes_sensitive_inputs_and_treats_query_literally(tmp_path):
    literal = '--flag=$(!) "[."'
    (tmp_path / ".env").write_text(literal)
    (tmp_path / "secrets.json").write_text(literal)
    (tmp_path / "binary").write_bytes(literal.encode() + b"\0")
    (tmp_path / "odd (name).txt").write_text("no\n" + literal)
    expected = {"lines": [{"file": "odd (name).txt", "line": 2, "text": literal, "excerpt": False}], "more": False}
    assert search_project(tmp_path, literal, use_rg=False) == expected
    assert search_project(tmp_path, literal) == expected


def test_text_proposal_rejects_junctions(tmp_path, monkeypatch):
    from _winapi import CreateJunction

    project = tmp_path / "project"
    project.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    original = external / "notes.txt"
    original.write_bytes(b"private")
    junction = project / "linked"
    native = True
    try:
        CreateJunction(str(external), str(junction))
    except PermissionError:
        native = False
        original_lstat = WindowsPath.lstat

        def lstat(path):
            if path == junction:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original_lstat(path)

        monkeypatch.setattr(WindowsPath, "lstat", lstat)
    try:
        with pytest.raises(ProjectError):
            inspect_code(project, ["linked/notes.txt"])
        with pytest.raises(ProjectError):
            prepare_text(project, tmp_path / "proposal", "linked/new.txt", "invalid")
    finally:
        if native:
            junction.rmdir()
    assert original.read_bytes() == b"private"


def test_text_proposal_rejects_nul_bytes(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "binary.txt").write_bytes(b"text\x00")
    with pytest.raises(ProjectError, match="texte UTF-8"):
        prepare_text(project, tmp_path / "proposal", "binary.txt", "changed", search="text")
    with pytest.raises(ProjectError, match="texte UTF-8"):
        prepare_text(project, tmp_path / "proposal", "new.txt", "text\0")


def test_git_adapters_are_literal_and_read_only(tmp_path):
    git = executable("git")
    if git is None:
        pytest.skip("Git indisponible")

    def command(*args):
        subprocess.run([git, *args], cwd=tmp_path, check=True, capture_output=True)

    command("init")
    selected = tmp_path / "[item].txt"
    selected.write_text("before\n")
    (tmp_path / "i.txt").write_text("other\n")
    command("add", "--", "[item].txt", "i.txt")
    selected.write_text("after\n")
    index = (tmp_path / ".git" / "index").read_bytes()
    assert "[item].txt" in inspect_git(tmp_path, "status")
    diff = inspect_git(tmp_path, "diff", "[item].txt")
    assert "+after" in diff and "a/i.txt" not in diff
    assert (tmp_path / ".git" / "index").read_bytes() == index
    command("config", "--local", "filter.fixture.clean", "cat")
    with pytest.raises(ProjectError, match="configuration Git"):
        inspect_git(tmp_path, "status")


@pytest.fixture
def finalize_tk_on_main_thread():
    yield
    # The pane and its callbacks form cycles. Wait for the test frame to
    # release them, then dispose Tk variables here, not in a later worker.
    gc.collect()


@pytest.mark.usefixtures("finalize_tk_on_main_thread")
def test_windows_conversation_offers_diff_before_effect(tmp_path):
    project = tmp_path / "selected"
    project.mkdir()
    file = project / "config.txt"
    file.write_text("url=ancienne_url", encoding="utf-8")
    reviews = []

    def submit(work):
        future = Future()
        future.set_result(work())
        return future

    root = tk.Tk()
    root.withdraw()
    try:
        pane = ConversationPane(root, None, None, None, None,
                                SimpleNamespace(directory=tmp_path / "runs", submit_project=submit,
                                                scheduler=SimpleNamespace(submit=submit)),
                                project=project, review_prepared=lambda *args: reviews.append(args))
        pane.entry_set('Cherche "ancienne_url" dans config.txt et remplace-la par "nouvelle_url"')
        pane.send()
        pane.poll_project()
        assert "nouvelle_url" in pane.proposal.diff and pane.action == "review_prepared"
        assert file.read_text(encoding="utf-8") == "url=ancienne_url"
        pane.confirm_action()
        assert len(reviews) == 1
        preview_proposal(*reviews[0]).apply(True)
        assert file.read_text(encoding="utf-8") == "url=nouvelle_url"
    finally:
        root.destroy()
